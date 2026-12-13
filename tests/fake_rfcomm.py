"""Mock for the native helper; used by the CLI integration tests only."""
import os
from pathlib import Path
import sys

from flowtoo import packet

mode = os.environ.get("MOCK_MODE", "normal")
print("READY", flush=True)
for line in sys.stdin:
    prefix, hexdata = line.rstrip("\n").split(" ", 1)
    assert prefix == "TX"
    data = bytes.fromhex(hexdata)
    with Path(os.environ["MOCK_LOG"]).open("a") as f:
        print(hexdata, file=f)
    if mode == "write_error":
        print("ERR RFCOMM write failed (mock)", flush=True)
        break
    if data[3:5] == b"\x8b\x00" and mode != "no_ready":
        reply = packet(4, bytes.fromhex("8b 55 00"))
        # Split a response and interleave WROTE to exercise the receive buffer.
        print("RX " + reply[:5].hex(), flush=True)
        print("WROTE", flush=True)
        print("RX " + reply[5:].hex(), flush=True)
        continue
    if data[3:6] == b"\xbd\x2b\x00" and mode != "silent":
        # Same shapes as a real FlowToo: device ID, then tab-indented JSON reports.
        print("RX " + packet(4, bytes.fromhex("bd 55 2b 25 d3 c6 23")).hex(), flush=True)
        print("WROTE", flush=True)
        for body in ('{\n\t"Command":\t"Channel/SetBrightness",\n\t"Brightness":\t60\n}',
                     '{\n\t"Command":\t"Sys/DevUpdateConf",\n\t"Time24Flag":\t1,\n\t"AutoPowerOff":\t30\n}',
                     '{\n\t"Command":\t"Tomato/GetList",\n\t"FinishFlag":\t0\n}'):
            print("RX " + packet(4, bytes.fromhex("01 55") + body.encode()).hex(), flush=True)
        continue
    if data[3:5] == b"\x8b\x01" and data[9:11] == b"\x01\0" and mode == "resend":
        print("RX " + packet(4, bytes.fromhex("8b 55 01 00 00")).hex(), flush=True)
    print("WROTE", flush=True)
