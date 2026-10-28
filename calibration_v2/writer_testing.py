from __future__ import annotations

import json
import re
import sys
import time
from collections import deque
from pathlib import Path

from .testing import Wire


class ProgramWire(Wire):
    def __init__(self,**kwargs):
        super().__init__(**kwargs)
        self.inputs=deque();self.planner=deque()
        self.parser_xyz=list(self.xyz)
        self.held=False
        self.hold_barrier=False
        self.drop_final_status=False
        self.barrier_acked=False
        self.startup=["",""]
        self.execution_delay=.001
        self.last_step=0
        self.fail_next_motion=False
        self.omit_wco_reports=0
        self.dwell_until=None
        self.dwell_scale=1.
        self.sleeping=False;self.sleep_alarm=False;self.sleep_supported=True
        self.lock_time=255;self.sleep_status=True;self.reset_status='Alarm'
        self.reset_wco=None
        self.build_options='VCD0'

    def tick(self):
        now=time.monotonic()
        if not self.held and self.planner and now-self.last_step>=self.execution_delay:
            self.xyz=list(self.planner.popleft());self.physical_xyz=list(self.xyz);self.last_step=now
        while self.inputs:
            text=self.inputs[0]
            if re.fullmatch(r'G4P\d+(?:\.\d+)?',text):
                if self.planner or self.hold_barrier:break
                if self.held:break
                duration=float(text[3:])*self.dwell_scale
                if duration:
                    if self.dwell_until is None:self.dwell_until=now+duration
                    if now<self.dwell_until:break
                self.dwell_until=None
                self.inputs.popleft();self.out("ok");self.barrier_acked=True
            elif text.startswith("G1 "):
                if len(self.planner)>=15:break
                self.inputs.popleft()
                if self.fail_next_motion:
                    self.fail_next_motion=False;self.out("error:2");continue
                for axis,value in re.findall(r"([XYZ])([-+0-9.]+)",text):self.parser_xyz["XYZ".index(axis)]=float(value)
                self.planner.append(tuple(self.parser_xyz));self.out("ok")
            else:
                self.inputs.popleft();self.out("ok")

    def read(self,size=4096):
        self.tick()
        return super().read(size)

    def write(self,data):
        if data==b"!":
            self.tx.append(data);self.held=True;return len(data)
        if data==b"~":
            self.tx.append(data);self.held=False;return len(data)
        if data==b"\x18":
            self.tx.append(data);self.inputs.clear();self.planner.clear();self.target=None
            self.dwell_until=None
            if self.sleeping:
                self.sleeping=False;self.sleep_alarm=True
                if self.reset_wco is not None:self.offset=list(self.reset_wco)
            self.held=False;self.parser_xyz=list(self.xyz);self.out("Grbl 1.1h ['$' for help]")
            return len(data)
        if data==b"?" and self.target is None:
            self.tx.append(data);self.tick()
            if self.barrier_acked and self.drop_final_status:return len(data)
            state=('Sleep' if self.sleep_status else 'Idle') if self.sleeping else self.reset_status if self.sleep_alarm else "Hold:0" if self.held else ("Run" if self.planner or self.inputs else "Idle")
            mpos=','.join(f'{x+o:.6f}' for x,o in zip(self.xyz,self.offset))
            wco=','.join(f'{o:.6f}' for o in self.offset)
            if self.omit_wco_reports:
                self.omit_wco_reports-=1
                work=','.join(f'{v:.6f}' for v in self.xyz)
                self.out(f'<{state}|WPos:{work}|FS:0,0>')
            else:
                self.out(f'<{state}|MPos:{mpos}|WCO:{wco}|FS:0,0>')
            return len(data)
        text=data.decode('ascii',errors='ignore').strip()
        if self.sleeping:
            self.tx.append(data);return len(data)  # GRBL sleep processes realtime bytes only.
        if text=='$I':
            result=super().write(data)
            self.rx=bytearray(f'[OPT:{self.build_options},15,128]\n'.encode())+self.rx
            return result
        if text=='$$':
            result=super().write(data)
            # Insert the lock-time setting before the next consumer reads the reply.
            self.rx=bytearray(f'$1={self.lock_time}\n'.encode())+self.rx
            return result
        if text=='$':
            self.tx.append(data);self.out('[HLP:$$ $G $I $N '+('$SLP ' if self.sleep_supported else '')+'$X ? ctrl-x]');self.out('ok');return len(data)
        if text=='$SLP':
            self.tx.append(data)
            if self.sleep_supported:
                self.sleeping=True;self.out('ok');self.out('[MSG:Sleeping]')
                # Gravity changes physical position without changing controller counts.
                self.physical_xyz[2]=0
            else:self.out('error:3')
            return len(data)
        if text=='$X':
            self.tx.append(data);self.sleep_alarm=False;self.out('[MSG:Caution: Unlocked]');self.out('ok');return len(data)
        if text=="$N":
            self.tx.append(data)
            for i,value in enumerate(self.startup):self.out(f'$N{i}={value}')
            self.out('ok');return len(data)
        if text in ("G21","G94","G90") or re.fullmatch(r'G4P\d+(?:\.\d+)?',text) or text.startswith("G1 "):
            self.tx.append(data);self.inputs.append(text);self.tick();return len(data)
        if text=='$G':self.parser_xyz=list(self.xyz)
        return super().write(data)


