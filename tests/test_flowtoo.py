import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

from PIL import Image
import zstandard as zstd

from flowtoo import HELPER, Responses, config, load_image, media, packet, render_text

ROOT = Path(__file__).resolve().parents[1]


class Protocol(unittest.TestCase):
    def test_upstream_flowtoo_goldens(self):
        # Values and hex frames verified against hass-divoom tests/goldens/FlowToo.
        self.assertEqual(packet(0x74, bytes([42])), bytes.fromhex("01 04 00 74 2a a2 00 02"))
        self.assertEqual(config(Brightness=42, Command="Channel/SetBrightness"), bytes.fromhex(
            "013600017b224272696768746e657373223a34322c22436f6d6d616e64223a224368616e6e656c2f5365744272696768746e657373227d061202"))
        self.assertEqual(config(ClockId=848, Command="Channel/SetClockSelectId"), bytes.fromhex(
            "013700017b22436c6f636b4964223a3834382c22436f6d6d616e64223a224368616e6e656c2f536574436c6f636b53656c6563744964227da51102"))
        self.assertEqual(packet(0x72, bytes([3, 1, 0, 30])), bytes.fromhex("01 07 00 72 03 01 00 1e 9b 00 02"))

    def test_length_checksum_and_split(self):
        p = packet(0x8b, b"\xff"*263)
        self.assertEqual(int.from_bytes(p[-3:-1], "little"), sum(p[1:-3]) & 65535)
        d = Responses()
        self.assertEqual(list(d.feed(b"\x00\xff" + p[:9])), [])
        self.assertEqual(list(d.feed(p[9:]+p)), [b"\x8b" + b"\xff"*263]*2)
        d = Responses()
        self.assertEqual(list(d.feed(bytes.fromhex("01 06 00 04 8b 55 00 ea 00 02"))),
                         [bytes.fromhex("04 8b 55 00")])

    def test_media_rgb565_endianness_and_header(self):
        img = Image.new("RGB", (128,128), "white")
        for x, c in enumerate(("red", "lime", "blue", "black")):
            img.putpixel((x,0), Image.new("RGB", (1,1), c).getpixel((0,0)))
        ps = media(img)
        size = int.from_bytes(ps[0][5:9], "little")
        for i, p in enumerate(ps[1:]):
            self.assertEqual(int.from_bytes(p[9:11], "little"), i)
            self.assertLessEqual(len(p[11:-3]), 256)
        payload = b"".join(p[11:-3] for p in ps[1:])
        self.assertEqual(len(payload), size)
        self.assertEqual(payload[:6], bytes.fromhex("25 01 03 e8 08 08"))
        self.assertEqual(int.from_bytes(payload[6:10], "big"), len(payload)-10)
        data = zstd.ZstdDecompressor().decompress(payload[10:])
        self.assertEqual(len(data), 128*128*2)
        self.assertEqual(data[:10], bytes.fromhex("f800 07e0 001f 0000 ffff"))

    def test_gif_uses_first_frame_and_preserves_aspect(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "test.gif"
            Image.new("RGB", (20,10), "red").save(p, save_all=True, append_images=[Image.new("RGB", (20,10), "blue")])
            img = load_image(p)
            self.assertEqual(img.getpixel((64,64)), (255,0,0))
            self.assertEqual(img.getpixel((64,0)), (0,0,0))

    def test_text_fits(self):
        img = render_text("Task completed")
        self.assertEqual(img.size, (128,128))
        self.assertIsNotNone(img.getbbox())
        self.assertGreater(img.getbbox()[0], 0)


class CLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        for f in ("flowtoo", "flowtoo.py"):
            shutil.copy2(ROOT/f, self.d/f)
        # The wrapper prefers the venv next to it; share ours so dependencies resolve.
        if (ROOT/".venv").exists():
            (self.d/".venv").symlink_to(ROOT/".venv")
        h = self.d/HELPER
        h.write_text("#!/usr/bin/env python3\n"+(ROOT/"tests/fake_rfcomm.py").read_text())
        h.chmod(0o755)
        self.log = self.d/"log"

    def cli(self, *argv, mode="normal"):
        return subprocess.run([self.d/"flowtoo", *argv], text=True, capture_output=True, timeout=10, env={
            **os.environ, "MOCK_MODE":mode, "MOCK_LOG":str(self.log), "FLOWTOO_MAC":"01:23:45:67:89:AB"})

    def test_example_control_commands(self):
        for cmd, value in (("brightness","30"), ("clock","848"), ("countdown","25:00")):
            run = self.cli(cmd, value)
            self.assertEqual(run.returncode, 0, run.stderr)
        data = self.log.read_text().splitlines()
        self.assertEqual(len(data), 4)
        self.assertEqual(data[0], "010400741e960002")
        self.assertEqual(data[-1], "0107007203011900960002")

    def test_dry_run_skips_helper(self):
        run = self.cli("--dry-run","--preview",self.d/"preview.png","text","Task completed")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue((self.d/"preview.png").is_file())
        self.assertFalse(self.log.exists())

    def test_image_cli_with_resend(self):
        img = self.d/"success.gif"
        Image.new("RGB",(16,16)).save(img)
        run = self.cli("image", img)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.log.unlink()
        run = self.cli("text", "Task completed", mode="resend")
        self.assertEqual(run.returncode, 0, run.stderr)
        frames = self.log.read_text().splitlines()
        self.assertGreater(len(frames), 4)
        self.assertEqual(frames[1], frames[3])

    def test_timeout_does_not_send_chunks(self):
        run = self.cli("text", "Task completed", mode="no_ready")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("no chunks were sent", run.stderr)
        self.assertEqual(len(self.log.read_text().splitlines()), 1)

    def test_helper_error_is_not_success(self):
        run = self.cli("clock", "848", mode="write_error")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("RFCOMM write failed", run.stderr)

    def test_status(self):
        run = self.cli("status")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.log.read_text().split(), ["010500bd2b00ed0002"])
        self.assertIn("  DeviceId: 600232741", run.stdout)
        self.assertIn("  Brightness: 60", run.stdout)
        self.assertIn("  24-hour clock (Time24Flag): on", run.stdout)
        self.assertIn("  Auto power-off (AutoPowerOff): 30", run.stdout)
        self.assertIn("Asked of the app\n  Tomato/GetList", run.stdout)

    def test_status_json(self):
        run = self.cli("status", "--json")
        self.assertEqual(run.returncode, 0, run.stderr)
        status = json.loads(run.stdout)
        self.assertEqual(status["DeviceId"], 600232741)
        self.assertEqual(status["Messages"][1], {"Command": "Sys/DevUpdateConf", "Time24Flag": 1, "AutoPowerOff": 30})

    def test_verbose_logs_frames_to_stderr(self):
        run = self.cli("--verbose", "status")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertRegex(run.stderr, r"\] TX 01 05 00 bd 2b 00 ed 00 02")
        self.assertIn("RX 04 bd 55 2b", run.stderr)
        self.assertEqual(self.cli("status").stderr, "")

    def test_status_without_reply_fails(self):
        run = self.cli("status", mode="silent")
        self.assertEqual(run.returncode, 1)
        self.assertIn("did not answer", run.stderr)

    def test_invalid_inputs(self):
        for cmd, val in (("brightness","101"),("countdown","00:60"),("clock","-1")):
            self.assertEqual(self.cli(cmd, val).returncode, 2)
        self.assertFalse(self.log.exists())


class LinuxHelper(unittest.TestCase):
    """The Linux helper's relay, driven through a socketpair instead of real Bluetooth."""

    def run_pump(self, stdin_text, device_sends=b""):
        import flowtoo_rfcomm_linux as helper
        ours, device = socket.socketpair()
        r, w = os.pipe()
        out_r, out_w = os.pipe()
        saved = os.dup(1)
        os.dup2(out_w, 1)
        sys.stdout.flush()
        try:
            if device_sends:
                device.sendall(device_sends)
            os.write(w, stdin_text.encode())
            os.close(w)
            code = helper.pump(ours, r)
        finally:
            sys.stdout.flush()
            os.dup2(saved, 1)
            os.close(saved)
            os.close(out_w)
        lines = os.read(out_r, 65536).decode().splitlines()
        device.setblocking(False)
        try:
            received = device.recv(65536)
        except BlockingIOError:
            received = b""
        for fd in (r, out_r):
            os.close(fd)
        ours.close()
        device.close()
        return code, lines, received

    def test_tx_is_written_and_acknowledged(self):
        code, lines, received = self.run_pump("TX 010400741e960002\n")
        self.assertEqual((code, lines, received), (0, ["WROTE"], bytes.fromhex("010400741e960002")))

    def test_device_bytes_are_reported_as_rx(self):
        code, lines, _ = self.run_pump("", device_sends=bytes.fromhex("04 8b 55 00"))
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["RX 048b5500"])

    def test_malformed_tx_is_an_error(self):
        code, lines, received = self.run_pump("TX zz\n")
        self.assertEqual((code, lines, received), (2, ["ERR Invalid transmit frame"], b""))

    def test_usage_error(self):
        proc = subprocess.run([sys.executable, str(ROOT/"flowtoo_rfcomm_linux.py"), "only-one-arg"],
                              text=True, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 2)
        self.assertTrue(proc.stdout.startswith("ERR Specify"))


if __name__ == "__main__":
    unittest.main()
