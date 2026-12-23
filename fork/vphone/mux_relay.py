#!/usr/bin/env python3
"""Relay for a vPhone usbmuxd socket: mux_relay.py <vm>/vphone-usbmuxd.sock

vPhone's socket cannot store pair records and reports UDIDs without the dash that
libimobiledevice expects. The relay does both, and keeps the pair record in RELAY_DIR.
"""

import os
import plistlib
import socket
import struct
import sys
import threading
from pathlib import Path

UPSTREAM = sys.argv[1]
FOLDER = Path(os.environ.get("RELAY_DIR", Path.home() / ".cache/lc-fork-lab"))
LISTEN = FOLDER / "usbmuxd.sock"
RECORD = FOLDER / "pair.plist"
HEADER = struct.Struct("<IIII")


def read_exactly(sock, size):
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise EOFError
        data += chunk
    return data


def read_packet(sock):
    size, version, kind, tag = HEADER.unpack(read_exactly(sock, HEADER.size))
    return read_exactly(sock, size - HEADER.size), version, kind, tag


def write_packet(sock, payload, version, kind, tag):
    sock.sendall(HEADER.pack(len(payload) + HEADER.size, version, kind, tag) + payload)


def with_dashed_udids(value):
    if isinstance(value, dict):
        return {
            key: f"{item[:8]}-{item[8:]}" if key in ("SerialNumber", "UDID") and len(item) == 24 else with_dashed_udids(item)
            for key, item in value.items()
        }
    return [with_dashed_udids(item) for item in value] if isinstance(value, list) else value


def pump(source, target):
    try:
        while data := source.recv(65536):
            target.sendall(data)
    except OSError:
        pass
    for sock in (source, target):
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def save_record(data):
    fd = os.open(RECORD, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(data)


def serve(client):
    with client, socket.socket(socket.AF_UNIX) as upstream:
        try:
            upstream.connect(UPSTREAM)
            while True:
                payload, version, kind, tag = read_packet(client)
                message = plistlib.loads(payload)
                request = message.get("MessageType")
                if request == "SavePairRecord":
                    save_record(message["PairRecordData"])
                    write_packet(client, plistlib.dumps({"MessageType": "Result", "Number": 0}), version, kind, tag)
                    continue
                if request == "ReadPairRecord" and RECORD.exists():
                    write_packet(client, plistlib.dumps({"PairRecordData": RECORD.read_bytes()}), version, kind, tag)
                    continue
                write_packet(upstream, payload, version, kind, tag)
                answer, version, kind, tag = read_packet(upstream)
                reply = plistlib.loads(answer)
                write_packet(client, plistlib.dumps(with_dashed_udids(reply)), version, kind, tag)
                if request == "Connect" and reply.get("Number") == 0:
                    threading.Thread(target=pump, args=(upstream, client), daemon=True).start()
                    pump(client, upstream)
                    return
                if request == "Listen":
                    pump(upstream, client)
                    return
        except (EOFError, OSError):
            pass


def main():
    FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
    LISTEN.unlink(missing_ok=True)
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(LISTEN))
    LISTEN.chmod(0o600)
    listener.listen(32)
    print(f"USBMUXD_SOCKET_ADDRESS=UNIX:{LISTEN}", flush=True)
    while True:
        threading.Thread(target=serve, args=(listener.accept()[0],), daemon=True).start()


main()
