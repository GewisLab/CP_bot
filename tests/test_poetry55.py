import base64
import copy
import io
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path

import numpy as np
from PIL import Image,ImageDraw
from writer3.poetry import validate_scene,poetry_setup,compose,save_bundle,composition_context,check_glyphs
from writer3.poetry_ai import AISettings,generate_scene,HTTP_USER_AGENT,_request
from writer3.poetry_media import ImageSettings,WorkflowStore,image_request
from writer3.poetry_trace import trace_graph,trace_image,simplify
from writer3.poetry_quality import inspect_scene
from writer3.poetry_workflow import Session,_image_quality
from writer3.poetry55_testing import fixture_image,fixture_transport

ROOT=Path(__file__).resolve().parent.parent
CACHE=ROOT/'output/test_cache';CACHE.mkdir(parents=True,exist_ok=True)


class TraceTests(unittest.TestCase):
    def test_cross_has_four_edges_chains_without_diagonal_shortcuts_or_retracing(self):
        mask=np.zeros((11,11),bool);mask[5,1:10]=True;mask[1:10,5]=True
        lines,report=trace_graph(mask)
        self.assertEqual(report['graph_edges'],16);self.assertEqual(len(lines),4)
        self.assertEqual(report['components'],1);self.assertEqual(report['endpoints'],4)
        edges=[]
        for line in lines:
            edges.extend(tuple(sorted((tuple(a),tuple(b)))) for a,b in zip(line,line[1:]))
        self.assertEqual(len(edges),len(set(edges)))

    def test_closed_loop_preserved_and_separate_lines_never_join(self):
        mask=np.zeros((15,15),bool);mask[2,2:9]=True;mask[8,2:9]=True;mask[2:9,2]=True;mask[2:9,8]=True;mask[11,2:9]=True
        lines,report=trace_graph(mask)
        self.assertEqual(report['components'],2);self.assertEqual(len(lines),2)
        self.assertTrue(any(line[0]==line[-1] for line in lines))

    def test_eyes_and_single_pixel_marks_are_preserved(self):
        mask=np.zeros((10,10),bool);mask[2,2]=True;mask[6,5:7]=True
        lines,report=trace_graph(mask)
        self.assertEqual(len(lines),2);self.assertEqual(report['isolated_marks'],1)
        self.assertTrue(all(len(line)>=2 for line in lines))

    def test_raster_trace_is_single_centerline_with_bounded_geometric_error(self):
        scene,report,png=trace_image(fixture_image(),'春江水暖鸭先知',{'canvas':[1000,1800]})
        self.assertLessEqual(report['max_raster_deviation_mm'],.1501)
        self.assertLess(report['p95_deviation_mm'],.15)
        self.assertEqual(report['deleted_components'],0);self.assertEqual(report['joined_gaps'],0)
        validate_scene(scene,scene['poem']);self.assertTrue(png.startswith(b'\x89PNG'))

    def test_straight_thick_line_becomes_one_path_not_two_outlines(self):
        im=Image.new('L',(500,200),255);ImageDraw.Draw(im).line((30,100,460,100),fill=0,width=9)
        out=io.BytesIO();im.save(out,format='PNG');scene,report,_=trace_image(out.getvalue(),'春')
        self.assertEqual(len(scene['paths']),1);self.assertEqual(report['topology']['components'],1)

    def test_rdp_never_bridges_existing_path_components(self):
        self.assertEqual(simplify([[0,0],[1,0],[2,0]],.15),[[0,0],[2,0]])
        result=simplify([[0,0],[1,2],[2,0]],.15);self.assertEqual(len(result),3)


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene=json.loads((ROOT/'examples/poetry/春江水暖_融合.scene.json').read_text(encoding='utf-8'))
        cls.context=composition_context(cls.scene['poem'],poetry_setup(),check_glyphs(cls.scene['poem'],ROOT/'data/graphics.txt'))
        cls.cfg=AISettings('http://localhost:9999/v1','fixture')

    def test_fragmented_image_is_flagged_for_simplification_without_deleting_lines(self):
        scene={'schema':'poetry-scene/1','poem':'春','description':'过密机器轨迹测试','paths':[
            {'label':f'线{i}','commands':[['M',50,30+i*6],['L',900,30+i*6]]} for i in range(81)]}
        original=copy.deepcopy(scene)
        quality=_image_quality(scene,None,{'paths':81,'commands':162})
        self.assertIn('machine_complexity',{i['code'] for i in quality['issues']})
        self.assertEqual(scene,original)

    def test_text_direct_scene_uses_42_strategy_and_never_sends_old_artwork(self):
        scene=json.loads((ROOT/'examples/poetry/春江水暖.scene.json').read_text('utf-8'))
        calls=[];result,report=generate_scene(scene['poem'],self.cfg,design_context=self.context,transport=fixture_transport(scene,calls))
        ops=[json.loads(c[-1]['content'])['operation'] for c in calls]
        self.assertEqual(ops,['new_artwork'])
        self.assertEqual(result,scene);self.assertEqual(report['strategy_source'],'4.2')
        self.assertTrue(all(not any(m['role']=='assistant' for m in c) for c in calls))

    def test_image_route_reviews_both_source_and_actual_trajectory_and_keeps_assets(self):
        calls=[];image_prompts=[]
        def image(settings,prompt,*a,**kw):image_prompts.append(prompt);return fixture_image()
        result,report=generate_scene(self.scene['poem'],self.cfg,design_context=self.context,mode='image',image_settings=ImageSettings('http://localhost:9999/v1','image'),vision_settings=self.cfg,
            transport=fixture_transport(self.scene,calls),image_transport=image)
        self.assertNotIn(self.scene['poem'],image_prompts[0]);self.assertNotIn('text_regions',image_prompts[0])
        review=next(c[-1]['content'] for c in calls if isinstance(c[-1]['content'],list))
        self.assertEqual(len([p for p in review if p['type']=='image_url']),2)
        self.assertNotEqual(review[1]['image_url']['url'],review[2]['image_url']['url'])
        self.assertEqual(report['quality']['checked'],'geometry_and_vision')
        with tempfile.TemporaryDirectory(dir=CACHE) as folder:
            work=compose(result['poem'],result,poetry_setup(),ROOT/'data/graphics.txt');save_bundle(work,folder,report)
            self.assertNotIn('_assets_bytes',report);self.assertTrue((Path(folder)/'画稿.png').exists())
            self.assertEqual(json.loads((Path(folder)/'artwork.json').read_text(encoding='utf-8'))['generation']['generation_mode'],'image')

    def test_missing_image_configuration_fails_before_any_model_call(self):
        calls=[]
        with self.assertRaisesRegex(ValueError,'配置'):generate_scene(self.scene['poem'],self.cfg,mode='image',transport=lambda *a:calls.append(a))
        self.assertEqual(calls,[])

    def test_conversion_repair_reuses_source_and_runs_visual_review_again(self):
        count={'image':0,'vision':0};fixture=fixture_transport(self.scene)
        def image(*args,**kw):count['image']+=1;return fixture_image()
        def vision(settings,messages,left):
            if isinstance(messages[-1]['content'],list):
                count['vision']+=1
                return json.dumps({'issues':[{'code':'trace','source':'conversion','message':'局部曲线转折需复核','bounds':[50,900,400,1400]}] if count['vision']==1 else []})
            return fixture(settings,messages,left)
        scene,report=generate_scene(self.scene['poem'],self.cfg,design_context=self.context,mode='image',image_settings=ImageSettings('http://localhost/v1','image'),vision_settings=self.cfg,transport=vision,image_transport=image)
        self.assertEqual(count,{'image':1,'vision':2});self.assertTrue(report['quality']['passed'])
        self.assertEqual(report['repairs'][0]['type'],'conversion')

    def test_unavailable_edit_regenerates_explicitly_without_switching_route(self):
        count={'image':0,'vision':0};fixture=fixture_transport(self.scene)
        def image(settings,prompt,left,source=None):
            count['image']+=1
            if source and settings.edits:raise ValueError('图像接口HTTP 404')
            return fixture_image()
        def vision(settings,messages,left):
            if isinstance(messages[-1]['content'],list):
                count['vision']+=1
                return json.dumps({'issues':[{'code':'shape','source':'artwork','message':'主景轮廓需要修复','bounds':[50,900,400,1400]}] if count['vision']==1 else []})
            return fixture(settings,messages,left)
        _,report=generate_scene(self.scene['poem'],self.cfg,design_context=self.context,mode='image',image_settings=ImageSettings('http://localhost/v1','image',edits=True),vision_settings=self.cfg,transport=vision,image_transport=image)
        self.assertEqual(count['image'],3);self.assertIn('regenerate_edit_unavailable',report['edit_modes'])
        self.assertEqual(report['generation_mode'],'image');self.assertTrue(report['quality']['passed'])

    def test_visual_failure_retains_inspectable_draft_without_claiming_pass(self):
        fixture=fixture_transport(self.scene)
        def vision(settings,messages,left):
            if isinstance(messages[-1]['content'],list):raise ValueError('visual service unavailable')
            return fixture(settings,messages,left)
        _,report=generate_scene(self.scene['poem'],self.cfg,design_context=self.context,mode='image',image_settings=ImageSettings('http://localhost/v1','image'),vision_settings=self.cfg,transport=vision,image_transport=lambda *a,**kw:fixture_image())
        self.assertFalse(report['quality']['passed']);self.assertFalse(report['quality']['aesthetic_verified'])
        self.assertIn('source',report['_assets_bytes']);self.assertEqual(report['generation_mode'],'image')

    def test_total_deadline_also_bounds_local_conversion(self):
        from unittest.mock import patch
        started=threading.Event()
        def slow(*a,**kw):started.set();time.sleep(.5);raise ValueError('late local result')
        began=time.monotonic()
        with patch('writer3.poetry_trace.trace_image',side_effect=slow):
            with self.assertRaisesRegex(ValueError,'时间上限'):
                generate_scene(self.scene['poem'],self.cfg,budget=.08,design_context=self.context,mode='image',image_settings=ImageSettings('http://localhost/v1','image'),vision_settings=self.cfg,transport=fixture_transport(self.scene),image_transport=lambda *a,**kw:fixture_image())
        self.assertTrue(started.is_set());self.assertLess(time.monotonic()-began,.35)

    def test_whole_scene_draws_all_objects_in_one_request(self):
        scene=json.loads((ROOT/'examples/poetry/春江水暖.scene.json').read_text('utf-8'))
        calls=[];fixture=fixture_transport(scene)
        def response(settings,messages,left):
            calls.append(json.loads(messages[-1]['content'])['operation'])
            return fixture(settings,messages,left)
        _,report=generate_scene(self.scene['poem'],self.cfg,transport=response,design_context=self.context)
        self.assertEqual(calls,['new_artwork'])
        self.assertNotIn('draw_object',calls)

    def test_roles_are_independent_encrypted_and_persist_default_mode(self):
        with tempfile.TemporaryDirectory(dir=CACHE) as folder:
            p=Path(folder)/'roles.json';store=WorkflowStore(p)
            self.assertEqual(store.value['mode'],'text')
            store.save('image',ImageSettings('https://image.example/v1','image','image-secret'),AISettings('https://vision.example/v1','vision','vision-secret'),2.4)
            self.assertNotIn('image-secret',p.read_text());self.assertNotIn('vision-secret',p.read_text())
            reopened=WorkflowStore(p);self.assertEqual(reopened.settings('vision').api_key,'vision-secret');self.assertEqual(reopened.settings('image').api_key,'image-secret');self.assertEqual(reopened.value['detail_mm'],2.4)

    def test_deadline_cancel_and_request_count_are_bounded(self):
        session=Session(1,None,None)
        for _ in range(8):session.call('fixture',lambda left:'ok')
        with self.assertRaisesRegex(ValueError,'八次'):session.call('fixture',lambda left:'bad')
        began=time.monotonic()
        with self.assertRaisesRegex(ValueError,'时间上限'):Session(.03,None,None).call('slow',lambda left:time.sleep(.5))
        self.assertLess(time.monotonic()-began,.3)
        cancel=threading.Event();cancel.set()
        with self.assertRaisesRegex(ValueError,'取消'):Session(1,cancel,None).call('fixture',lambda left:'bad')

    def test_duplicate_and_backtracking_are_visible_quality_issues(self):
        scene=copy.deepcopy(self.scene);scene['paths'].append(copy.deepcopy(scene['paths'][0]))
        scene['paths'].append({'label':'乱线','commands':[['M',30,1400],['L',900,1400],['L',40,1400],['L',890,1400]]})
        quality=inspect_scene(scene,self.context)
        codes={i['code'] for i in quality['issues']}
        self.assertIn('duplicate',codes);self.assertIn('backtracking',codes);self.assertTrue(quality['adoptable'])

    def test_title_crossing_is_blocking_and_not_adoptable(self):
        scene=copy.deepcopy(self.scene);scene['paths'][0]['commands']=[['M',350,450],['L',750,450]]
        quality=inspect_scene(scene,self.context);self.assertFalse(quality['adoptable'])
        self.assertEqual(quality['issues'][0]['severity'],'blocking')

    def test_declared_connection_cannot_hide_a_floating_branch(self):
        scene={'schema':'poetry-scene/1','poem':'春','description':'树与枝的连接测试','paths':[
            {'label':'树','commands':[['M',100,30],['L',100,550]]},
            {'label':'枝','commands':[['M',400,300],['L',900,400]]},
            {'label':'树纹','commands':[['M',110,100],['L',110,500]]}]}
        owner=[{'object_id':'a','role':'contour'},{'object_id':'b','role':'contour'},{'object_id':'a','role':'detail'}]
        plan={'relations':[{'a':'a','b':'b','type':'connected'}]}
        quality=inspect_scene(scene,None,owner,plan)
        self.assertIn('missing_contact',{i['code'] for i in quality['issues']})
        scene['paths'][1]['commands'][0]=['M',100,300]
        self.assertNotIn('missing_contact',{i['code'] for i in inspect_scene(scene,None,owner,plan)['issues']})

    def test_legitimate_contact_is_allowed_but_transparent_occlusion_is_reported(self):
        scene={'schema':'poetry-scene/1','poem':'春','description':'结构测试','paths':[
            {'label':'前景','commands':[['M',100,100],['L',400,100],['L',400,400],['L',100,400],['L',100,100]]},
            {'label':'后景','commands':[['M',30,250],['L',900,250]]},
            {'label':'细节','commands':[['M',130,140],['L',160,150]]}]}
        owner=[{'object_id':'a','role':'contour'},{'object_id':'b','role':'environment'},{'object_id':'a','role':'detail'}]
        plan={'relations':[{'a':'a','b':'b','type':'contact'}]}
        self.assertNotIn('object_crossing',{i['code'] for i in inspect_scene(scene,None,owner,plan)['issues']})
        plan['relations'][0]['type']='occludes'
        self.assertIn('transparent_occlusion',{i['code'] for i in inspect_scene(scene,None,owner,plan)['issues']})


class HTTPTests(unittest.TestCase):
    def test_cloudflare_error_is_explained_without_leaking_provider_body(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                body=json.dumps({'error_code':1010,'detail':'blocked: private-provider-body secret'}).encode()
                self.send_response(403);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            url=f'http://127.0.0.1:{server.server_port}/v1'
            for call in (lambda:image_request(ImageSettings(url,'image','secret'),'画稿',5),
                         lambda:_request(AISettings(url,'vision','secret'),[],5)):
                with self.assertRaisesRegex(ValueError,'HTTP 403（Cloudflare 1010）') as error:call()
                self.assertNotIn('secret',str(error.exception));self.assertNotIn('private-provider-body',str(error.exception))
        finally:server.shutdown();server.server_close();thread.join(2)

    def test_image_base64_url_edit_protocol_and_no_auth_on_download(self):
        png=fixture_image();requests=[];mode=['base64']
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                requests.append((self.path,dict(self.headers),b''));self.send_response(200);self.send_header('Content-Length',str(len(png)));self.end_headers();self.wfile.write(png)
            def do_POST(self):
                body=self.rfile.read(int(self.headers['Content-Length']));requests.append((self.path,dict(self.headers),body))
                item={'b64_json':base64.b64encode(png).decode()} if mode[0]=='base64' else {'url':f'http://127.0.0.1:{self.server.server_port}/media.png'}
                payload=json.dumps({'data':[item]}).encode();self.send_response(200);self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            settings=ImageSettings(f'http://127.0.0.1:{server.server_port}/v1','image','secret',quality='high',edits=True)
            self.assertTrue(image_request(settings,'白描',10).startswith(b'\x89PNG'))
            self.assertEqual(requests[0][0],'/v1/images/generations');self.assertEqual(json.loads(requests[0][2])['quality'],'high')
            mode[0]='url';image_request(settings,'修改',10,source=png)
            self.assertEqual(requests[1][0],'/v1/images/edits');self.assertIn(b'name="image"',requests[1][2]);self.assertIn(b'filename="draft.png"',requests[1][2])
            self.assertNotIn('Authorization',requests[-1][1])
            self.assertTrue(all(headers.get('User-Agent')==HTTP_USER_AGENT for _,headers,_ in requests))
        finally:server.shutdown();server.server_close();thread.join(2)


if __name__=='__main__':unittest.main()
