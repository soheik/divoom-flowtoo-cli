#!/usr/bin/env python3
"""Send display commands to one explicitly selected Divoom FlowToo."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import time

SIZE = 128
ROOT = Path(__file__).resolve().parent
MAC = re.compile(r"(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}", re.I)
READY = b"\x04\x8b\x55"
MEDIA_ACK = b"\x04\xbd\x55\x13\x01\x05\x00"  # documented MiniToo reply; not required on FlowToo


def packet(op, data=b""):
    core = (len(data) + 3).to_bytes(2, "little") + bytes([op]) + data
    return b"\x01" + core + (sum(core) & 65535).to_bytes(2, "little") + b"\x02"


def config(**fields):
    return packet(1, json.dumps(fields, sort_keys=True, separators=(",", ":")).encode())


class Responses:
    """Decode length/checksum framing across arbitrary RFCOMM receive boundaries."""
    def __init__(self):
        self.buf = bytearray()

    def feed(self, data):
        self.buf.extend(data)
        while self.buf:
            n = self.buf.find(1)
            if n < 0:
                self.buf.clear()
                break
            del self.buf[:n]
            if len(self.buf) < 3:
                break
            length = int.from_bytes(self.buf[1:3], "little")
            end = length + 4
            if not 3 <= length <= 4096:
                del self.buf[:1]
                continue
            if len(self.buf) < end:
                break
            check = int.from_bytes(self.buf[end - 3:end - 1], "little")
            if self.buf[end - 1] == 2 and sum(self.buf[1:end - 3]) & 65535 == check:
                body = bytes(self.buf[3:end - 3])
                del self.buf[:end]
                yield body
            else:
                del self.buf[:1]


def load_image(path):
    from PIL import Image, ImageOps
    with Image.open(path) as f:
        f.seek(0)  # intentional: one frame, even if the file is an animated GIF
        img = ImageOps.exif_transpose(f).convert("RGBA")
    ratio = min(SIZE / img.width, SIZE / img.height)
    w, h = (max(1, min(SIZE, round(x * ratio))) for x in img.size)
    img = img.resize((w, h), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (SIZE, SIZE))
    canvas.paste(img, ((SIZE-w)//2, (SIZE-h)//2), img)
    return canvas


def render_text(value, font_file=None):
    from PIL import Image, ImageDraw, ImageFont
    if not value.strip() or len(value) > 300:
        raise ValueError("text must contain 1–300 characters")
    img = Image.new("RGB", (SIZE, SIZE))
    d = ImageDraw.Draw(img)
    candidates = [font_file] if font_file else (
        ["/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc"]
        if not value.isascii() else [])
    font = None
    for size in range(26, 7, -1):
        font = None
        for name in candidates:
            try:
                font = ImageFont.truetype(name, size)
                break
            except OSError:
                if font_file:
                    raise ValueError(f"cannot open font: {font_file}") from None
        if not font and not value.isascii():
            raise ValueError("for non-ASCII text, use --font with a font containing those characters")
        font = font or ImageFont.load_default(size)
        fits = lambda s: d.textlength(s, font=font) <= SIZE - 10
        lines = []
        for par in value.splitlines():
            line = ""
            for ch in par:
                if line and not fits(line + ch):
                    # Prefer word-wrap for prose; otherwise break at a character.
                    stem, sep, tail = line.rpartition(" ")
                    if sep and stem and fits(tail + ch):
                        lines.append(stem)
                        line = tail + ch
                    else:
                        lines.append(line.rstrip())
                        line = ch.lstrip()
                else:
                    line += ch
            lines.append(line.rstrip())
        label = "\n".join(lines)
        bbox = d.multiline_textbbox((0, 0), label, font=font, spacing=3, align="center")
        w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
        if w <= SIZE - 8 and h <= SIZE - 8:
            d.multiline_text(((SIZE-w)//2-bbox[0], (SIZE-h)//2-bbox[1]), label,
                             font=font, fill="white", spacing=3, align="center")
            return img
    raise ValueError("text is too long to fit a single frame")


def media(img):
    import zstandard as zstd
    from PIL import Image
    if img.size != (SIZE, SIZE):
        raise ValueError("encoder requires a 128×128 frame")
    rgb = img.convert("RGB").quantize(colors=255, dither=Image.Dither.NONE).convert("RGB")
    src = rgb.tobytes()
    packed = bytearray(SIZE * SIZE * 2)
    for i in range(SIZE * SIZE):
        r, g, b = src[3*i:3*i+3]
        packed[2*i:2*i+2] = bytes(((r & 248) | (g >> 5), ((g & 28) << 3) | (b >> 3)))
    z = zstd.ZstdCompressor(compression_params=zstd.ZstdCompressionParameters.from_level(
        20, window_log=16, write_content_size=True)).compress(packed)
    blob = bytes.fromhex("25 01 03 e8 08 08") + len(z).to_bytes(4, "big") + z
    total = len(blob).to_bytes(4, "little")
    return [packet(0x8b, b"\0"+total)] + [
        packet(0x8b, b"\1"+total+i.to_bytes(2, "little")+blob[pos:pos+256])
        for i, pos in enumerate(range(0, len(blob), 256))]


# macOS talks RFCOMM through the Swift helper built by install.sh; Linux uses a Python one.
HELPER = "flowtoo-rfcomm" if sys.platform == "darwin" else "flowtoo_rfcomm_linux.py"


class Link:
    def __init__(self, args, verbose=False):
        self.verbose = verbose
        self.started = time.monotonic()
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.proc.stdout, selectors.EVENT_READ)
        self.buf = bytearray()
        self.decoder = Responses()

    def log(self, direction, data):
        if self.verbose:
            shown = data.hex(" ") if len(data) <= 24 else data[:24].hex(" ") + f" ... ({len(data)} bytes)"
            print(f"[{time.monotonic() - self.started:6.3f}s] {direction} {shown}", file=sys.stderr)

    def feed(self, line):
        frames = list(self.decoder.feed(bytes.fromhex(line[3:])))
        for f in frames:
            self.log("RX", f)
        return frames

    def close(self):
        self.selector.close()
        with contextlib.suppress(OSError):
            self.proc.stdin.close()
        try:
            self.proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()

    def status(self, end):
        while True:
            p = self.buf.find(b"\n")
            if p >= 0:
                line = self.buf[:p].decode("ascii", "replace")
                del self.buf[:p+1]
                if line.startswith("ERR "):
                    raise OSError(line[4:])
                return line
            if not self.selector.select(max(0, end-time.monotonic())):
                return None
            raw = os.read(self.proc.stdout.fileno(), 8192)
            if not raw:
                raise OSError("Bluetooth helper closed the connection")
            self.buf.extend(raw)

    def until(self, event, seconds):
        limit = time.monotonic() + seconds
        frames = []
        while time.monotonic() < limit:
            line = self.status(limit)
            if line is None:
                break
            if line == event:
                return frames
            if line.startswith("RX "):
                frames.extend(self.feed(line))
        raise TimeoutError(f"Bluetooth helper did not report {event}")

    def write(self, data):
        self.log("TX", data)
        self.proc.stdin.write(b"TX " + data.hex().encode("ascii") + b"\n")
        self.proc.stdin.flush()
        return self.until("WROTE", 5)

    def receive(self, seconds):
        limit = time.monotonic() + seconds
        frames = []
        while True:
            line = self.status(limit)
            if line is None:
                return frames
            if line.startswith("RX "):
                frames.extend(self.feed(line))
            if time.monotonic() >= limit:
                return frames


def transmit(link, packets, is_media=False, send_without_request=False):
    if not is_media:
        for p in packets:
            link.write(p)
            link.receive(0.08)
        return "RFCOMM write completed; check the FlowToo screen."
    heard = link.write(packets[0])
    deadline = time.monotonic() + 2
    ready = any(f.startswith(READY + b"\0") for f in heard)
    while not ready and time.monotonic() < deadline:
        ready = any(f.startswith(READY + b"\0") for f in link.receive(0.05))
    if not ready and not send_without_request:
        raise TimeoutError("FlowToo did not request the image; no chunks were sent")
    pending = []
    sent = set()
    budget = len(packets) - 1
    ack = False

    def process(frames):
        nonlocal budget, ack
        for f in frames:
            if f == MEDIA_ACK:
                ack = True
            if f.startswith(READY + b"\1") and len(f) >= 6:
                i = int.from_bytes(f[4:6], "little")
                if i in sent:
                    pending.append(i)
        while pending and budget:
            i = pending.pop(0)
            budget -= 1
            for f in link.write(packets[i+1]):
                if f == MEDIA_ACK:
                    ack = True
                if f.startswith(READY+b"\1") and len(f) >= 6:
                    j = int.from_bytes(f[4:6], "little")
                    if j in sent:
                        pending.append(j)

    for i, p in enumerate(packets[1:]):
        sent.add(i)
        process(link.write(p))
        process(link.receive(0.015))
    deadline = time.monotonic()+0.5
    while time.monotonic() < deadline:
        process(link.receive(min(0.05, max(0, deadline-time.monotonic()))))
    suffix = "reply observed" if ack else "no documented final reply observed"
    return f"Sent {len(packets)-1} image chunks; {suffix}. Check the FlowToo screen."


STATUS_REQUEST = packet(0xbd, b"\x2b\x00")  # device info; FlowToo then reports its state


def read_status(link, quiet=0.5, limit=3.0):
    """Collect replies to the device-info request until the device goes quiet."""
    frames = link.write(STATUS_REQUEST)
    end = time.monotonic() + limit
    while time.monotonic() < end:
        more = link.receive(min(quiet, max(0, end - time.monotonic())))
        if not more:
            break
        frames.extend(more)
    return parse_status(frames)


def parse_status(frames):
    status = {"DeviceId": None, "Messages": []}
    for f in frames:
        if len(f) < 3 or f[0] != 4 or f[2] != 0x55:
            continue
        op, data = f[1], f[3:]
        if op == 0xbd and data[:1] == b"\x2b" and len(data) >= 5:
            status["DeviceId"] = int.from_bytes(data[1:5], "little")
        elif op == 0x01:
            with contextlib.suppress(ValueError):
                status["Messages"].append(json.loads(data.rstrip(b"\0").decode("utf-8")))
    if status["DeviceId"] is None and not status["Messages"]:
        raise TimeoutError("FlowToo did not answer the status request")
    return status


# Sys/DevUpdateConf keys: (label, True when the value is a 0/1 switch).
# LTime and SProt are matched by value to LockScreenTime and ScreenProtection in the app's Sys/GetConf.
SETTINGS = {
    "Time24Flag": ("24-hour clock", True),
    "TemperatureMode": ("Temperature mode", False),
    "DateFormat": ("Date format", False),
    "NotificationSound": ("Notification sound", False),
    "OnOffVolume": ("Power on/off sound", False),
    "BluetoothAutoConnect": ("Bluetooth auto-connect", True),
    "AutoPowerOff": ("Auto power-off", False),
    "LTime": ("Screen lock time", False),
    "SProt": ("Screen protection", True),
    "Language": ("Language code", False),
}


def format_setting(key, value):
    label, switch = SETTINGS.get(key, (key, False))
    shown = ("on" if value else "off") if switch and value in (0, 1) else value
    return f"  {label} ({key}): {shown}" if key in SETTINGS else f"  {key}: {shown}"


def format_status(status):
    lines = ["Device", f"  DeviceId: {status['DeviceId']}"]
    requests = []
    for m in status["Messages"]:
        cmd = m.get("Command", "?")
        fields = {k: v for k, v in m.items() if k != "Command"}
        if cmd == "Channel/SetBrightness":
            lines += ["Display", f"  Brightness: {fields.get('Brightness')}"]
        elif cmd == "Sys/DevUpdateConf":
            lines.append("Settings")
            lines += [format_setting(k, v) for k, v in fields.items()]
        else:
            requests.append(cmd)
    if requests:
        lines += ["Asked of the app", "  " + ", ".join(requests)]
    return "\n".join(lines)


def bounded(low, high):
    def convert(s):
        try:
            n = int(s)
            if low <= n <= high:
                return n
        except ValueError:
            pass
        raise argparse.ArgumentTypeError(f"expected an integer from {low} to {high}")
    return convert


def duration(s):
    if not re.fullmatch(r"[0-9]{1,2}:[0-5][0-9]", s) or s in ("0:00", "00:00"):
        raise argparse.ArgumentTypeError("expected M:SS or MM:SS, 00:01–99:59")
    return tuple(map(int, s.split(":")))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mac", default=os.environ.get("FLOWTOO_MAC"), help="paired device address (or FLOWTOO_MAC)")
    p.add_argument("--channel", type=bounded(1, 30), default=1, help="RFCOMM channel, default 1")
    p.add_argument("--verbose", action="store_true", help="print sent and received frames with timestamps to stderr")
    p.add_argument("--dry-run", action="store_true", help="build packets without Bluetooth")
    p.add_argument("--preview", type=Path, help="save the 128×128 text/image frame as a PNG")
    p.add_argument("--send-without-request", action="store_true", help="try media chunks if the device doesn't request them")
    sub = p.add_subparsers(dest="cmd", required=True)
    x = sub.add_parser("text", help="render one still frame")
    x.add_argument("value")
    x.add_argument("--font", help="path to a font file for text")
    sub.add_parser("image", help="send PNG/JPEG/GIF; only the first frame").add_argument("value", type=Path)
    sub.add_parser("brightness", help="brightness between 0 and 100").add_argument("value", type=bounded(0, 100))
    sub.add_parser("clock", help="select a clock face by numeric ID").add_argument("value", type=bounded(0, 2**31-1))
    sub.add_parser("countdown", help="start the device countdown").add_argument("value", type=duration)
    sub.add_parser("devices", help="list locally paired FlowToo devices")
    sub.add_parser("status", help="show device ID, brightness and settings").add_argument(
        "--json", action="store_true", help="print the decoded replies as JSON")
    a = p.parse_args(argv)
    is_media = a.cmd in ("text", "image")
    if (a.preview or a.send_without_request) and not is_media:
        p.error("--preview and --send-without-request require text or image")
    try:
        helper = ROOT / HELPER
        if a.cmd == "devices":
            if a.dry_run:
                p.error("devices needs Bluetooth, not --dry-run")
            return subprocess.run([helper, "list"], check=False).returncode

        if is_media:
            img = render_text(a.value, a.font) if a.cmd == "text" else load_image(a.value)
            if a.preview:
                img.save(a.preview, format="PNG")
            packets = media(img)
        elif a.cmd == "brightness":
            packets = [packet(0x74, bytes([a.value])), config(Command="Channel/SetBrightness", Brightness=a.value)]
        elif a.cmd == "clock":
            packets = [config(Command="Channel/SetClockSelectId", ClockId=a.value)]
        elif a.cmd == "status":
            packets = [STATUS_REQUEST]
        else:
            packets = [packet(0x72, bytes([3, 1, *a.value]))]
        if a.dry_run:
            print(f"{a.cmd}: {len(packets)} packet(s), {sum(map(len, packets))} bytes; nothing sent.")
            for b in packets[:1] if is_media else packets:
                print(b.hex(" "))
            return 0
        if not a.mac or not MAC.fullmatch(a.mac) or (":" in a.mac and "-" in a.mac):
            p.error("set FLOWTOO_MAC (see flowtoo devices) or pass --mac AA:BB:CC:DD:EE:FF")
        link = Link([helper, a.mac.replace("-", ":"), str(a.channel)], a.verbose)
        try:
            link.until("READY", 20)
            if a.cmd == "status":
                status = read_status(link)
                print(json.dumps(status, ensure_ascii=False, indent=2) if a.json else format_status(status))
            else:
                print(transmit(link, packets, is_media, a.send_without_request))
        finally:
            link.close()
        return 0
    except FileNotFoundError as e:
        if e.filename and str(e.filename).endswith("/" + HELPER):
            print("flowtoo: Bluetooth helper missing. Run ./install.sh.", file=sys.stderr)
        else:
            print(f"flowtoo: {e}", file=sys.stderr)
    except (OSError, ValueError, ImportError) as e:
        print(f"flowtoo: {e}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
