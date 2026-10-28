import copy
import io
import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from writer3.font_replacement import replace_font
from writer3.image_import import convert_file
from writer3.poetry import compose,poetry_setup,glyph_library,save_bundle
from writer3.manual_layout import apply_layout,group_bounds

ROOT=Path(__file__).resolve().parents[1]


def font_file(path,text='春江'):
    library=glyph_library(str(ROOT/'data/graphics.txt'));buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w') as archive:
        for char in dict.fromkeys(text):
            values=[];flags=[]
            for stroke in library[char]:
                for i,(x,y) in enumerate(stroke):values.extend([x+.2*y,-y]);flags.append(0 if i==0 else 1)
            data=struct.pack('>Hi',ord(char),len(values))+struct.pack(f'>{len(values)}f',*values)
            archive.writestr(str(ord(char)),data+struct.pack('>i',len(flags))+bytes(flags))
    path.write_bytes(struct.pack('>ii',5,48)+bytes(48)+buffer.getvalue());return path


class FontReplacementTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name);self.setup=poetry_setup();self.font=ROOT/'data/graphics.txt'
        path=self.folder/'source.svg';path.write_text('<svg xmlns="http://www.w3.org/2000/svg"><path d="M10 20 L150 90 L80 160" fill="none" stroke="black"/></svg>','utf-8')
        self.scene,_=convert_file(path,'春江',self.setup,self.font)
        self.work=compose('春江',self.scene,self.setup,self.font)

    def test_font_changes_now_and_keeps_painting_scene_and_placement(self):
        before=copy.deepcopy(self.work);result=replace_font(self.work,self.setup,font_file(self.folder/'changed.gfont'))
        self.assertNotEqual([s for s in before['strokes'] if s['phase']=='text'],[s for s in result['strokes'] if s['phase']=='text'])
        self.assertEqual(before['scene'],result['scene']);self.assertEqual(self.work,before)
        for a,b in zip(group_bounds(before,'painting'),group_bounds(result,'painting')):self.assertAlmostEqual(a,b,places=3)
        self.assertTrue(result['lettering_size']['passed']);self.assertTrue(result['glyph_source_sha256'])

    def test_horizontal_flow_and_glyph_positions_survive_persistence(self):
        original=apply_layout(self.work,self.setup,{'schema':'poetry-manual-layout/1',
                             'text_flow':{'orientation':'horizontal','per_line':2,'center':True}})
        result=replace_font(original,self.setup,font_file(self.folder/'changed.gfont'))
        self.assertEqual(result['manual_layout']['text_flow']['orientation'],'horizontal')
        rebuilt=compose(result['input'],result['scene'],self.setup,result['glyph_source'],result['manual_layout'])
        self.assertEqual(rebuilt['strokes'],result['strokes'])
        save_bundle(result,self.folder/'export')
        saved=json.loads((self.folder/'export/artwork.json').read_text('utf-8'))
        self.assertEqual(saved['strokes'],result['strokes'])

    def test_missing_glyph_preserves_original_work(self):
        before=copy.deepcopy(self.work)
        with self.assertRaises(ValueError):replace_font(self.work,self.setup,font_file(self.folder/'missing.gfont','春'))
        self.assertEqual(self.work,before)

    def test_integrated_scene_replaces_font_without_regenerating_scene(self):
        source=json.loads((ROOT/'examples/poetry/春江水暖_融合.scene.json').read_text('utf-8'))
        original=compose(source['poem'],source,self.setup,self.font)
        result=replace_font(original,self.setup,font_file(self.folder/'integrated.gfont',source['poem']))
        self.assertEqual(result['scene'],source)
        self.assertTrue(result['lettering_size']['passed'])
        rebuilt=compose(result['input'],source,self.setup,result['glyph_source'],result['manual_layout'])
        self.assertEqual(rebuilt['strokes'],result['strokes'])


if __name__=='__main__':unittest.main()
