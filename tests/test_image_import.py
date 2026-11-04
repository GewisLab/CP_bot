import copy
import hashlib
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image,ImageDraw

from writer3.image_import import convert_file,svg_scene,png_bytes,scene_box
from writer3.lettering_size import assessment,validate,LetteringSizeError
from writer3.manual_layout import apply_layout,drag_state
from writer3.poetry import compose,poetry_setup,save_bundle,validate_scene,paths_for,IMPORTED_SCENE_SCHEMA

ROOT=Path(__file__).resolve().parents[1]
SVG='<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200">{}</svg>'


class ImageImportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.folder=Path(self.temp.name)
        self.setup=poetry_setup();self.font=ROOT/'data/graphics.txt'

    def tearDown(self):self.temp.cleanup()

    def convert_svg(self,body,raw=''):
        p=self.folder/'source.svg';p.write_text(SVG.format(body),encoding='utf-8')
        scene,report=convert_file(p,raw,self.setup,self.font)
        return compose(raw,scene,self.setup,self.font),report

    def png(self,transparent=False):
        im=Image.new('RGBA',(400,300),(0,0,0,0) if transparent else 'white');d=ImageDraw.Draw(im)
        d.ellipse((30,30,370,270),outline='black',width=8)
        d.line((40,150,360,150),fill='black',width=6)
        p=self.folder/'source.png';im.save(p);return p

    def test_one_circle_needs_no_fabricated_strokes(self):
        w,r=self.convert_svg('<circle cx="100" cy="100" r="60" stroke="black" fill="none"/>')
        self.assertEqual(len(w['scene']['paths']),1)
        self.assertEqual(w['strokes'][0]['points'][0],w['strokes'][0]['points'][-1])
        self.assertTrue(r['quality']['adoptable']);self.assertEqual(len(w['strokes']),1)

    def test_custom_large_paper_is_used_for_import_and_execution_paths(self):
        self.setup=poetry_setup(area_width=640,area_height=900)
        work,_=self.convert_svg('<path d="M20 30 L180 170" fill="none" stroke="black"/>')
        self.assertEqual(work['paper_mm'],[640,900])
        self.assertEqual(paths_for(work,self.setup,self.font),[s['points'] for s in work['strokes']])
        self.assertGreater(max(p[0] for stroke in work['strokes'] for p in stroke['points']),280)

    def test_horizontal_and_vertical_single_lines_remain_nonzero(self):
        for endpoint in ('150 10','10 150'):
            w,_=self.convert_svg(f'<path d="M10 10 L{endpoint}" fill="none" stroke="red"/>')
            self.assertEqual(len(w['strokes']),1);self.assertNotEqual(*w['strokes'][0]['points'])
            validate(w,self.setup)

    def test_svg_groups_use_and_viewbox_transforms(self):
        data='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><defs><path id="a" d="M0 0 L10 10"/></defs><g transform="translate(10 20) scale(2)"><use href="#a"/><path d="M20 0 L20 10"/></g></svg>'
        s,r=svg_scene(data.encode(),'');self.assertEqual(len(s['paths']),2)
        a,b=s['paths'];dx=a['commands'][1][1]-a['commands'][0][1]
        self.assertAlmostEqual(b['commands'][0][1]-a['commands'][0][1],2*dx,places=4)

    def test_quadratic_bezier_conversion_and_disjoint_subpaths(self):
        w,_=self.convert_svg('<path d="M0 0 Q30 60 90 0 M100 100 L150 150" fill="none" stroke="blue"/>')
        self.assertEqual(len(w['scene']['paths']),2)
        self.assertEqual(w['scene']['paths'][0]['commands'][1][0],'C')
        self.assertNotEqual(w['strokes'][0]['points'][-1],w['strokes'][1]['points'][0])

    def test_filled_shapes_outline_once_and_skip_white_background(self):
        w,r=self.convert_svg('<rect width="200" height="200" fill="white"/><rect x="30" y="40" width="80" height="90" fill="red" stroke="black"/>')
        self.assertEqual(len(w['strokes']),1);self.assertEqual(r['conversion']['filled_shapes_outlined'],1)
        self.assertEqual(w['strokes'][0]['points'][0],w['strokes'][0]['points'][-1])

    def test_hidden_and_transparent_shapes_are_not_drawn(self):
        w,_=self.convert_svg('<g display="none"><circle r="50"/></g><path d="M0 0 L20 20" stroke="black" fill="none"/><circle r="40" opacity="0"/><circle r="30" visibility="hidden"/>')
        self.assertEqual(len(w['strokes']),1)

    def test_unsupported_visual_elements_are_explicit_errors(self):
        for body in ('<text>字</text>','<image href="x.png"/>','<clipPath/>','<filter/>','<use href="https://example.com/x.svg#a"/>'):
            with self.subTest(body=body),self.assertRaises(ValueError):self.convert_svg(body)

    def test_empty_or_malformed_svg_is_rejected(self):
        for data in (b'<svg',SVG.format('').encode(),SVG.format('<path d="M0 0 L0 0"/>').encode()):
            with self.assertRaises(ValueError):svg_scene(data,'')

    def test_png_transparency_composites_to_white(self):
        s,r=convert_file(self.png(True),'',self.setup,self.font,smoothing=0)
        self.assertEqual(r['conversion']['alpha_background'],'white')
        self.assertGreater(len(s['paths']),0);self.assertLess(r['conversion']['ink_fraction'],.1)
        self.assertEqual(r['conversion']['deleted_components'],0)
        self.assertEqual(r['conversion']['joined_gaps'],0)

    def test_coloured_png_edge_mode_is_offline_and_reviewable(self):
        im=Image.new('RGB',(320,240),'#dae6ed');d=ImageDraw.Draw(im)
        d.rectangle((30,50,130,200),fill='red');d.ellipse((170,30,290,180),fill='blue')
        p=self.folder/'colors.png';im.save(p)
        s,r=convert_file(p,'',self.setup,self.font,mode='edges')
        self.assertGreaterEqual(len(s['paths']),2);self.assertFalse(r['network_used'])
        self.assertIn('binary',r['_assets_bytes']);self.assertEqual(r['conversion']['import_mode'],'edges')

    def test_blank_and_solid_png_need_explicit_retry(self):
        for color in ('white','black'):
            p=self.folder/'blank.png';Image.new('RGB',(100,100),color).save(p)
            with self.assertRaises(ValueError):convert_file(p,'',self.setup,self.font)

    def test_dense_scene_does_not_silently_truncate(self):
        body=''.join(f'<path d="M{i} 0 L{i} 100"/>' for i in range(601))
        with self.assertRaisesRegex(ValueError,'过密'):self.convert_svg(body)

    def test_pure_art_fit_preserves_portrait_aspect_and_uses_paper_height(self):
        w,_=self.convert_svg('<path d="M0 0 L20 200" stroke="black" fill="none"/>')
        a,b=w['strokes'][0]['points'];self.assertAlmostEqual((b[1]-a[1])/(b[0]-a[0]),10,places=3)
        self.assertGreater(b[1]-a[1],400);self.assertFalse(assessment(w)['applicable'])
        with self.assertRaisesRegex(ValueError,'完整书画'):paths_for(w,self.setup,self.font,single=True)

    def test_pure_art_can_drag_resize_recompose_and_export(self):
        w,r=self.convert_svg('<circle cx="60" cy="60" r="40"/>')
        state=drag_state(w,None,'painting','resize',(-100,-100),self.setup)
        moved=apply_layout(w,self.setup,state)
        state=drag_state(w,state,'painting','move',(15,-10),self.setup);moved=apply_layout(w,self.setup,state)
        save_bundle(moved,self.folder/'export',r)
        exported=json.loads((self.folder/'export/artwork.json').read_text('utf-8'))
        restored=compose('',exported['scene'],self.setup,self.font,exported['manual_layout'])
        self.assertEqual(moved['strokes'],restored['strokes'])
        self.assertEqual(paths_for(restored,self.setup,self.font),[s['points'] for s in moved['strokes']])

    def test_import_with_lettering_reports_small_cells_without_rejecting_them(self):
        w,_=self.convert_svg('<circle cx="60" cy="60" r="40"/>','春江水暖鸭先知')
        self.assertEqual(len(w['glyphs']),7);self.assertTrue(assessment(w)['passed'])
        bad=copy.deepcopy(w);bad['glyphs'][0]['cell_bounds']=[0,0,59,60]
        self.assertEqual(validate(bad,self.setup)['characters'][0]['width_mm'],59.)
        bad['drawing_only']=True
        self.assertEqual(validate(bad,self.setup)['basis'],'occupied_character_cell')
        bad['glyphs'][0]['cell_bounds']=[0,0,0,60]
        with self.assertRaises(LetteringSizeError):validate(bad,self.setup)

    def test_original_bytes_hash_and_all_assets_survive_resave(self):
        p=self.png();s,r=convert_file(p,'',self.setup,self.font)
        w=compose('',s,self.setup,self.font);save_bundle(w,self.folder/'one',r)
        save_bundle(w,self.folder/'two')
        for kind,path in w['generation']['assets'].items():
            self.assertTrue(Path(path).is_file());self.assertEqual(Path(path).parent,self.folder/'two')
        original=Path(w['generation']['assets']['original_png']).read_bytes()
        self.assertEqual(original,p.read_bytes());self.assertEqual(hashlib.sha256(original).hexdigest(),r['source_sha256'])
        self.assertNotEqual(w['generation']['assets']['source'],w['generation']['assets']['binary'])

    def test_ai_scene_contract_is_unchanged(self):
        w,_=self.convert_svg('<circle r="20"/>');s=copy.deepcopy(w['scene']);s['schema']='poetry-scene/1'
        with self.assertRaises(ValueError):validate_scene(s,'')

    def test_cancel_and_invalid_settings(self):
        p=self.png();event=threading.Event();event.set()
        with self.assertRaisesRegex(ValueError,'取消'):convert_file(p,'',self.setup,self.font,cancel=event)
        for kwargs in ({'threshold':0},{'smoothing':float('nan')},{'resolution':100},{'mode':'unknown'}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):convert_file(p,'',self.setup,self.font,**kwargs)


if __name__=='__main__':unittest.main()
