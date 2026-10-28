"""Repeatable local-only v5 acceptance, without real model or serial access."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RELEASE = ROOT.parent


def main():
    records = RELEASE/'核验记录'
    records.mkdir(exist_ok=True)
    sys.path.insert(0, str(ROOT))
    suite = unittest.defaultTestLoader.discover(str(ROOT/'tests'))
    with (records/'v55_unit.txt').open('w', encoding='utf-8') as log:
        result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    report = {'ok': result.wasSuccessful(), 'tests': result.testsRun,
              'failures':len(result.failures), 'errors':len(result.errors),
              'real_hardware_opened':False, 'live_ai_provider_verified':False}
    (records/'v55_unit.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    assert report['ok'], 'unit tests failed'
    command=[sys.executable,str(ROOT/'poetry_workbench.py'),'--self-test',str(records/'v55_gui_source.json')]
    subprocess.run(command,check=True,timeout=180,cwd=ROOT)
    exe=RELEASE/'发布_v5.5/BrushPoetry5_5.exe'
    if exe.exists():
        subprocess.run([str(exe),'--self-test',str(records/'v55_gui_exe.json')],check=True,timeout=180,cwd=RELEASE)
    print(json.dumps({'ok':True,'unit_tests':result.testsRun,'exe_tested':exe.exists()}))


if __name__=='__main__':main()
