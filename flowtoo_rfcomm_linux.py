#!/usr/bin/env python3
"""Linux counterpart of RFCOMM.swift: speaks the same line protocol with flowtoo.py.

    flowtoo_rfcomm_linux.py list              print "ADDRESS<TAB>NAME" for paired FlowToo devices
    flowtoo_rfcomm_linux.py ADDRESS CHANNEL   open RFCOMM, then READY / TX / WROTE / RX / ERR lines
"""
import os
import re
import selectors
import socket
import subprocess
import sys


def send_line(line):
    print(line, flush=True)


def paired_flowtoo():
    # BlueZ older than 5.65 has no "devices Paired"; fall back to "paired-devices".
    for query in (["devices", "Paired"], ["paired-devices"]):
        run = subprocess.run(["bluetoothctl", *query], capture_output=True, text=True, check=False)
        if run.returncode == 0 and run.stdout.strip():
            break
    for line in run.stdout.splitlines():
        m = re.match(r"Device\s+((?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2})\s+(.*)", line.strip())
        if m and "flowtoo" in re.sub(r"[^a-z0-9]", "", m[2].lower()):
            yield m[1].upper(), m[2]


def pump(sock, stdin_fd):
    """Relay TX lines from stdin to the socket and socket bytes back as RX lines."""
    selector = selectors.DefaultSelector()
    selector.register(sock, selectors.EVENT_READ, "sock")
    selector.register(stdin_fd, selectors.EVENT_READ, "stdin")
    pending = bytearray()
    while True:
        # Report what the device sent before honouring a closed stdin.
        for key, _ in sorted(selector.select(), key=lambda ev: ev[0].data != "sock"):
            if key.data == "sock":
                data = sock.recv(4096)
                if not data:
                    send_line("ERR Bluetooth channel closed")
                    return 2
                send_line("RX " + data.hex())
                continue
            raw = os.read(stdin_fd, 65536)
            if not raw:
                return 0
            pending.extend(raw)
            while (end := pending.find(b"\n")) >= 0:
                line = bytes(pending[:end]).decode("ascii", "replace")
                del pending[:end + 1]
                try:
                    prefix, hexdata = line.split(" ", 1)
                    if prefix != "TX":
                        raise ValueError
                    frame = bytes.fromhex(hexdata)
                except ValueError:
                    send_line("ERR Invalid transmit frame")
                    return 2
                try:
                    sock.sendall(frame)
                except OSError as e:
                    send_line(f"ERR RFCOMM write failed ({e})")
                    return 2
                send_line("WROTE")


def run(args):
    if args == ["list"]:
        for address, name in paired_flowtoo():
            print(f"{address}\t{name}")
        return 0
    if len(args) != 2 or not args[1].isdigit() or not 1 <= int(args[1]) <= 30:
        send_line("ERR Specify a paired FlowToo Bluetooth address and channel")
        return 2
    if not hasattr(socket, "AF_BLUETOOTH") or not hasattr(socket, "BTPROTO_RFCOMM"):
        send_line("ERR This Python has no Bluetooth RFCOMM sockets (Linux with BlueZ is required)")
        return 2
    sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    try:
        sock.settimeout(15)
        sock.connect((args[0], int(args[1])))
        sock.settimeout(None)
    except OSError as e:
        sock.close()
        send_line(f"ERR RFCOMM open failed ({e}); pair FlowToo with bluetoothctl and disconnect Bluetooth audio or the phone's Divoom app if in use")
        return 2
    with sock:
        send_line("READY")
        return pump(sock, sys.stdin.fileno())


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
