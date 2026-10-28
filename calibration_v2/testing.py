"""Protocol fixture and frozen GUI self-test; never opens a hardware port."""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from pathlib import Path


class Wire:
    def __init__(self, **kwargs):
        self.port = None
        self.dtr = self.rts = False
        self.is_open = False
        self.rx = bytearray()
        self.tx = []
        self.xyz = [10., 20., 0.]
        self.physical_xyz = list(self.xyz)
        self.target = None
        self.offset = [7., 9., 0.]
        self.hold_motion = False
        self.stalled = False
        self.drop = False
        self.inches = False
        self.after_status = None

    def open(self):
        self.is_open = True
        self.out("Grbl 1.1h ['$' for help]")

    def out(self, text):
        if not self.drop:
            self.rx.extend((text+"\n").encode("ascii"))

    def read(self, size=4096):
        if not self.is_open:
            raise OSError("fixture disconnected")
        if not self.rx:
            time.sleep(.001)
        data = bytes(self.rx[:size])
        del self.rx[:size]
        return data

    def write(self, data):
        if not self.is_open:
            raise OSError("fixture disconnected")
        self.tx.append(data)
        if data == b"\x85":
            self.target = None
            return len(data)
        if data == b"?":
            if self.target is not None:
                self.xyz = list(self.target)
                if not self.stalled:
                    self.physical_xyz = list(self.target)
                if not self.hold_motion:
                    self.target = None
            scale = 25.4 if self.inches else 1
            mpos = ",".join(f"{(x+o)/scale:.6f}" for x, o in zip(self.xyz, self.offset))
            wco = ",".join(f"{x/scale:.6f}" for x in self.offset)
            self.out(f"<{'Jog' if self.target is not None else 'Idle'}|MPos:{mpos}|WCO:{wco}|FS:0,0>")
            if self.after_status:
                self.after_status()
            return len(data)
        text = data.decode("ascii").strip()
        if text == "$I":
            self.out("[VER:1.1h.20261017:PROTOCOL_FIXTURE]")
        elif text == "$$":
            for key, value in {13: int(self.inches), 100: 80, 101: 80, 102: 250,
                               110: 4000, 111: 4000, 112: 500, 20: 0, 21: 0, 22: 0}.items():
                self.out(f"${key}={value}")
        elif text == "$G":
            self.out("[GC:G0 G54 G17 G21 G90 G94 M5 M9 T0 F0 S0]")
        elif text.startswith("$J=G91 G21 "):
            self.target = list(self.xyz)
            for axis, amount in re.findall(r"([XYZ])([-+0-9.]+)", text):
                self.target["XYZ".index(axis)] += float(amount)
        else:
            self.out("error:20")
            return len(data)
        self.out("ok")
        return len(data)

    def close(self):
        self.is_open = False


