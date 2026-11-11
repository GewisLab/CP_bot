from writer3.poetry55_testing import fixture_transport
import copy
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from calibration_v2.artwork import bbox
from calibration_v2.writer_protocol import DirectLink, checked_program
from calibration_v2.writer_testing import ProgramWire
from writer3.poetry import (check_glyphs, compose, export_machine_bundle, paths_for,
                           poem_text, save_bundle, validate_scene, poetry_setup)
from writer3.poetry_ai import AISettings, generate_scene

ROOT=Path(__file__).resolve().parent.parent
GRAPHICS=ROOT/'data/graphics.txt'
Setup=poetry_setup


class PoetryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.make_poetry_examples import ducks,moon_pine,lotus
        cls.scenes=[ducks(),moon_pine(),lotus()]
        cls.cache=ROOT/'output/poetry4/test_cache';cls.cache.mkdir(parents=True,exist_ok=True)

    def test_normalization_never_fabricates_or_silently_drops_content(self):
        self.assertEqual(poem_text('明月松间照，\n清泉石上流。'),'明月松间照清泉石上流')
        for text in ('','abc','春江1水暖','春江水暖🐤','甲'*65):
            with self.assertRaises(ValueError):poem_text(text)
        with self.assertRaisesRegex(ValueError,'字库缺少'):check_glyphs('𰻞',GRAPHICS)

    def test_full_poems_preserve_all_characters_strokes_direction_and_order(self):
        for scene in self.scenes:
            work=compose(scene['poem'],scene,Setup(),GRAPHICS)
            self.assertEqual(''.join(g['char'] for g in work['glyphs']),scene['poem'])
            glyphs=check_glyphs(scene['poem'],GRAPHICS)
            for index,char in enumerate(scene['poem']):
                strokes=[s for s in work['strokes'] if s.get('char_index')==index]
                self.assertEqual([s['order'] for s in strokes],list(range(1,len(glyphs[char])+1)))
                for stroke,median in zip(strokes,glyphs[char]):
                    self.assertEqual(len(stroke['points']),len(median))
                    for a,b,p,q in zip(median,median[1:],stroke['points'],stroke['points'][1:]):
                        if b[0]!=a[0]:self.assertEqual(b[0]>a[0],q[0]>p[0])
                        if b[1]!=a[1]:self.assertEqual(b[1]>a[1],q[1]<p[1])
            self.assertTrue(all(s['phase']=='text' for s in work['strokes'][:sum(g['strokes'] for g in work['glyphs'])]))

    def test_custom_arbitrary_poem_is_not_a_template_lookup(self):
        scene=copy.deepcopy(self.scenes[1]);scene['poem']='云随雁影过千峰'
        work=compose(scene['poem'],scene,Setup(),GRAPHICS)
        self.assertEqual(work['title'],'云随雁影过千峰')
        self.assertEqual(len(work['glyphs']),7)

    def test_default_separation_top_margin_and_free_glyph_size(self):
        work=compose(self.scenes[0]['poem'],self.scenes[0],Setup(top_margin=10),GRAPHICS)
        for index in range(7):
            b=bbox([p for s in work['strokes'] if s.get('char_index')==index for p in s['points']])
            self.assertAlmostEqual(max(b[2]-b[0],b[3]-b[1]),70.,delta=.002)
        text_bottom=max(p[1] for s in work['strokes'] if s['phase']=='text' for p in s['points'])
        art_top=min(p[1] for s in work['strokes'] if s['phase']=='painting' for p in s['points'])
        self.assertGreater(art_top,text_bottom+10)
        for setup in (Setup(area_width=100,area_height=100),Setup(char_size=50)):
            result=compose(self.scenes[0]['poem'],self.scenes[0],setup,GRAPHICS)
            self.assertEqual(len(result['glyphs']),7)
        with self.assertRaises(ValueError):compose(self.scenes[0]['poem'],self.scenes[0],Setup(top_margin=550),GRAPHICS)
        new=paths_for(work,Setup(top_margin=30),GRAPHICS)
        self.assertNotEqual(new,[s['points'] for s in work['strokes']])

    def test_untrusted_geometry_code_nan_overflow_and_wrong_poem_rejected(self):
        variants=[]
        for value in (float('nan'),float('inf'),-1,1001,True,'1'):
            s=copy.deepcopy(self.scenes[1]);s['paths'][0]['commands'][0][1]=value;variants.append(s)
        s=copy.deepcopy(self.scenes[1]);s['paths'][0]['commands'][1][0]='G1';variants.append(s)
        s=copy.deepcopy(self.scenes[1]);s['paths'][0]['commands'][1][0]='M';variants.append(s)
        s=copy.deepcopy(self.scenes[1]);s['gcode']='G1 Z-100';variants.append(s)
        s=copy.deepcopy(self.scenes[1]);s['poem']='床前明月光';variants.append(s)
        s=copy.deepcopy(self.scenes[1]);s['paths']*=20;variants.append(s)
        for s in variants:
            with self.assertRaises(ValueError):validate_scene(s,self.scenes[1]['poem'])

    def test_real_http_contract_sends_only_poem_and_gets_checked_geometry(self):
        scene=self.scenes[1];received=[]
        fixture=fixture_transport(scene)
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                received.append((self.path,dict(self.headers),json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                payload=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':fixture(None,received[-1][2]['messages'],10)}}]}).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            cfg=AISettings(f'http://127.0.0.1:{server.server_port}/v1','fixture','fixture-secret')
            result,report=generate_scene(scene['poem'],cfg)
            self.assertEqual(result,scene);self.assertEqual(report['attempts'],1)
            path,headers,body=received[0]
            self.assertEqual(path,'/v1/chat/completions');self.assertEqual(headers['Authorization'],'Bearer fixture-secret')
            self.assertEqual(body['response_format'],{'type':'json_object'})
            self.assertNotIn('fixture-secret',json.dumps(cfg.public()))
            self.assertNotIn('up_z',json.dumps(body));self.assertNotIn('origin',json.dumps(body))
        finally:server.shutdown();server.server_close();thread.join(2)

    def test_timeout_and_cancel_are_bounded_even_when_provider_hangs(self):
        cfg=AISettings('http://localhost:9999/v1','fixture')
        def slow(*args):time.sleep(.6);return json.dumps(self.scenes[0])
        began=time.monotonic()
        with self.assertRaisesRegex(ValueError,'时间上限'):generate_scene(self.scenes[0]['poem'],cfg,budget=.05,transport=slow)
        self.assertLess(time.monotonic()-began,.4)
        cancel=threading.Event();cancel.set()
        with self.assertRaisesRegex(ValueError,'取消'):generate_scene(self.scenes[0]['poem'],cfg,cancel=cancel,transport=slow)

    def test_format_repair_is_bounded_and_no_fixed_template_fallback(self):
        cfg=AISettings('http://localhost:9999/v1','fixture');fixture=fixture_transport(self.scenes[0]);calls=[]
        def response(settings,messages,left):
            calls.append(messages)
            return 'bad' if len(calls)==1 else fixture(settings,messages,left)
        result,report=generate_scene(self.scenes[0]['poem'],cfg,transport=response)
        self.assertEqual(result,self.scenes[0]);self.assertEqual(report['attempts'],2)
        with self.assertRaises(ValueError):generate_scene(self.scenes[0]['poem'],cfg,transport=lambda *a:'{}')
        with self.assertRaisesRegex(ValueError,'凭据'):
            generate_scene(self.scenes[0]['poem'],AISettings('https://example.com/v1','fixture','SECRET'),transport=lambda *a:'SECRET')
        with self.assertRaises(ValueError):AISettings('http://example.com/v1','fixture','SECRET').endpoint()

    def test_paper_preview_and_calibrated_program_are_exportable_without_motion(self):
        work=compose(self.scenes[0]['poem'],self.scenes[0],Setup(),GRAPHICS)
        wire=ProgramWire();link=DirectLink(serial_factory=lambda **kw:wire)
        self.addCleanup(link.close);link.connect('TEST');setup=Setup()
        with tempfile.TemporaryDirectory(dir=self.cache) as folder:
            report=save_bundle(work,folder,{'mode':'fixture'})
            self.assertFalse(report['hardware_executed']);self.assertTrue((Path(folder)/'作品预览.png').exists())
            with self.assertRaises(ValueError):export_machine_bundle(work,setup,link.snapshot(),link.generation,GRAPHICS,folder)
            self.assertFalse((Path(folder)/'书画.gcode').exists())
            setup.record('origin',link.snapshot(),link.generation);setup.apply_heights(-1,1,link.snapshot(),link.generation)
            before=list(wire.tx)
            p=export_machine_bundle(work,setup,link.snapshot(),link.generation,GRAPHICS,folder)
            self.assertEqual(wire.tx,before);checked_program(p['lines'])
            self.assertEqual(p['strokes'],len(work['strokes']))
            self.assertEqual(sum('已落笔' in cp['label'] for cp in p['checkpoints']),len(work['strokes']))

    def test_default_paper_and_custom_paper_are_used_without_clamping(self):
        from writer3.model import Setup as LegacySetup
        for scene in self.scenes:
            work=compose(scene['poem'],scene,Setup(),GRAPHICS)
            self.assertEqual(work['paper_mm'],[280.,500.])
            self.assertTrue(all(0<=p[0]<=280 and 0<=p[1]<=500 for s in work['strokes'] for p in s['points']))
            custom=poetry_setup(area_width=450,area_height=700)
            larger=compose(scene['poem'],scene,custom,GRAPHICS)
            self.assertEqual(larger['paper_mm'],[450,700])
            self.assertEqual(paths_for(larger,custom,GRAPHICS),[s['points'] for s in larger['strokes']])
        old=LegacySetup(origin=[-20,15],up_z=-1,down_z=1,write_feed=700,inset=60,edge_clearance=60,top_margin=30)
        new=poetry_setup(old)
        self.assertEqual((new.area_width,new.area_height,new.inset,new.edge_clearance,new.top_margin),(420,594,60,60,30))
        self.assertEqual((new.origin,new.up_z,new.down_z,new.write_feed),(old.origin,old.up_z,old.down_z,old.write_feed))

    def test_revision_uses_previous_scene_keeps_poem_and_limits_repair(self):
        cfg=AISettings('http://localhost:9999/v1','fixture');previous=self.scenes[0]
        revised=copy.deepcopy(previous);revised['description']='修正鸭头并保留双鸭布局'
        messages=[]
        def response(settings,conversation,left):
            messages.extend(copy.deepcopy(conversation));return fixture_transport(revised)(settings,conversation,left)
        result,report=generate_scene(previous['poem'],cfg,previous_scene=previous,instruction='修正鸭头',transport=response)
        self.assertEqual(report['mode'],'online_ai_revision');self.assertEqual(result,revised)
        self.assertEqual(json.loads(messages[-2]['content']),previous)
        self.assertEqual(json.loads(messages[-1]['content'])['revision'],'修正鸭头')
        a=compose(previous['poem'],previous,Setup(),GRAPHICS);b=compose(previous['poem'],result,Setup(),GRAPHICS)
        self.assertEqual([s for s in a['strokes'] if s['phase']=='text'],[s for s in b['strokes'] if s['phase']=='text'])
        with self.assertRaises(ValueError):generate_scene('明月松间照',cfg,previous_scene=previous,instruction='修改',transport=response)

    def test_provider_profiles_encrypt_persist_and_restore_custom_and_common(self):
        from writer3.poetry_providers import PRESETS,ProviderStore
        self.assertIn('deepseek',PRESETS)
        with tempfile.TemporaryDirectory(dir=self.cache) as folder:
            path=Path(folder)/'providers.json';store=ProviderStore(path)
            store.save('deepseek',AISettings('https://api.deepseek.com','deepseek-flash','test-deepseek-key'))
            custom=store.add_custom('我的服务')
            store.save(custom,AISettings('https://example.com/v1','my-model','test-custom-key',False,8192))
            text=path.read_text(encoding='utf-8')
            self.assertNotIn('test-deepseek-key',text);self.assertNotIn('test-custom-key',text)
            self.assertIn('dpapi-user:',text)
            reopened=ProviderStore(path)
            self.assertEqual(reopened.selected,custom)
            self.assertEqual(reopened.profile('deepseek')['api_key'],'test-deepseek-key')
            self.assertEqual(reopened.profile(custom)['api_key'],'test-custom-key')
            self.assertEqual(reopened.profile(custom)['max_output_tokens'],8192)
            self.assertFalse(reopened.profile(custom)['json_mode'])

    def test_fresh_regeneration_never_replays_old_scene_even_after_duplicate_retry(self):
        from writer3.poetry_ai import geometry_overlap
        cfg=AISettings('http://localhost:9999/v1','fixture');old=copy.deepcopy(self.scenes[0])
        old['description']='PRIVATE_OLD_COMPOSITION_MARKER'
        new=copy.deepcopy(old);new['description']='全新构图'
        for path in new['paths']:
            for command in path['commands']:
                for i in range(1,len(command),2):command[i]=round(1000-command[i],3)
        calls=[];fixture=fixture_transport(new)
        def response(settings,messages,left):
            calls.append(copy.deepcopy(messages))
            return json.dumps(old if len(calls)==1 else new)
        result,report=generate_scene(old['poem'],cfg,avoid_scene=old,transport=response)
        self.assertEqual(result,new);self.assertGreaterEqual(report['attempts'],2)
        self.assertFalse(report['old_scene_sent']);self.assertLess(geometry_overlap(result,old),.7)
        for messages in calls:
            self.assertFalse(any(m['role']=='assistant' for m in messages))
            self.assertNotIn('PRIVATE_OLD_COMPOSITION_MARKER',json.dumps(messages))
        with self.assertRaisesRegex(ValueError,'修改要求'):
            generate_scene(old['poem'],cfg,instruction='修正鸭头',transport=response)

    def test_reworded_description_cannot_disguise_duplicate_new_artwork(self):
        cfg=AISettings('http://localhost:9999/v1','fixture');old=self.scenes[0]
        duplicate=copy.deepcopy(old);duplicate['description']='新名字'
        for p in duplicate['paths']:p['label']='新标签'
        duplicate['paths'].reverse()
        result,report=generate_scene(old['poem'],cfg,avoid_scene=old,transport=fixture_transport(duplicate))
        self.assertFalse(report['quality']['passed'])
        self.assertIn('recycled',{i['code'] for i in report['quality']['issues']})


if __name__=='__main__':unittest.main()
