"""Compare the local migration without printing any decrypted credential."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from writer3.model import Setup
from writer3.z_reference import ZReference
from writer3.poetry_providers import ProviderStore


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--original',type=Path,required=True)
    old=parser.parse_args().original
    new=ROOT.parent/'工作记录';records=ROOT.parent/'核验记录';checks=[]
    for name in ('位置与笔高.json','Z顶部参考.json','生成作品.json','作品历史.json','AI设置.json'):
        if (old/name).exists():
            assert json.loads((old/name).read_text(encoding='utf-8'))==json.loads((new/name).read_text(encoding='utf-8')),name
            checks.append(name+' values match')
    old_store=ProviderStore(old/'模型商配置.json');new_store=ProviderStore(new/'模型商配置.json')
    assert old_store.selected==new_store.selected and old_store.ids()==new_store.ids()
    for identity in old_store.ids():assert old_store.profile(identity)==new_store.profile(identity)
    checks.append('all provider settings and decrypted keys match; keys were not printed')
    setup=Setup.load(new/'位置与笔高.json');z=ZReference.load(new/'Z顶部参考.json')
    assert not setup.confirmed and not z.confirmed
    checks.append('connection confirmations are not inherited')
    original={p.name:digest(p) for p in old.glob('*.json')}
    with tempfile.TemporaryDirectory(dir=records,prefix='isolation_') as tmp:
        copied=Path(tmp)/'位置与笔高.json';shutil.copy2(new/'位置与笔高.json',copied)
        probe=Setup.load(copied);probe.write_feed+=1;probe.save(copied)
        assert Setup.load(copied).write_feed!=setup.write_feed
        assert original=={p.name:digest(p) for p in old.glob('*.json')}
    checks.append('changing a v5 setup copy leaves all v4 JSON files unchanged')
    report={'ok':True,'checks':checks,'original_json_sha256':original,'plaintext_keys_logged':False}
    (records/'migration_check.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'checks':len(checks)}))


if __name__=='__main__':main()
