import copy
import tempfile
import unittest
from pathlib import Path

from PIL import Image,ImageDraw
from writer3.line_editor import LineEditor
from writer3.image_import import convert_file
from writer3.poetry import IMPORTED_SCENE_SCHEMA,compose,poetry_setup,save_bundle

ROOT=Path(__file__).resolve().parents[1]


def scene():
    return {'schema':IMPORTED_SCENE_SCHEMA,'poem':'','description':'线条测试',
            'paths':[{'label':'a','commands':[['M',10,100],['L',990,100]]},
                     {'label':'b','commands':[['M',100,200],['L',800,200]]},
                     {'label':'c','commands':[['M',100,400],['L',300,500]]}]}


class LineEditorTests(unittest.TestCase):
    def test_box_selects_crossing_segments_with_both_endpoints_outside(self):
        model=LineEditor(scene())
        self.assertEqual(model.select_box([400,80,500,220]),{0,1})
        self.assertEqual(model.select_box([200,470,400,550],True),{0,1,2})

    def test_hit_chooses_nearest_line_and_selected_node(self):
        model=LineEditor(scene())
        self.assertEqual(model.hit([500,102],5),0);self.assertIsNone(model.hit([500,120],5))
        model.selection={2};self.assertEqual(model.node([302,501],5),(2,1))

    def test_group_translation_clamps_without_distorting_or_mutating_source(self):
        original=scene();model=LineEditor(original);model.selection={0,1}
        result=model.translated(model.scene,model.selection,1000,-1000)
        self.assertEqual(result['paths'][0]['commands'][0],['M',20,0])
        self.assertEqual(result['paths'][0]['commands'][1],['L',1000,0])
        self.assertEqual(result['paths'][1]['commands'][0],['M',110,100])
        self.assertEqual(original,scene());self.assertEqual(model.scene,scene())

    def test_node_change_undo_redo_and_invalid_change_leave_valid_scene(self):
        model=LineEditor(scene());new=model.moved_node(model.scene,(2,1),[400,550])
        model.commit(new,{2});self.assertTrue(model.edited)
        self.assertTrue(model.undo());self.assertEqual(model.scene,scene())
        self.assertTrue(model.redo());self.assertEqual(model.scene,new)
        invalid=model.moved_node(model.scene,(2,1),[100,400])
        with self.assertRaises(ValueError):model.commit(invalid)
        self.assertEqual(model.scene,new)

    def test_delete_all_allows_new_lines_and_undo_restores_original(self):
        model=LineEditor(scene());model.selection={0,1,2};model.delete()
        self.assertEqual(model.scene['paths'],[])
        model.add([[30,30],[60,60],[90,70]])
        self.assertEqual(len(model.scene['paths']),1)
        model.undo();model.undo();self.assertEqual(model.scene,scene());self.assertFalse(model.edited)

    def test_add_clamps_to_frame_and_does_not_add_a_single_click(self):
        model=LineEditor(scene())
        self.assertFalse(model.add([[50,50],[50,50]]))
        model.add([[-30,-20],[100,100],[1300,800]])
        path=model.scene['paths'][-1]
        self.assertEqual(path['commands'][0],['M',0,0]);self.assertEqual(path['commands'][-1],['L',1000,600])

    def test_confirmation_and_export_use_edited_paths_and_retain_original(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);path=folder/'source.png'
            image=Image.new('RGB',(100,100),'white');ImageDraw.Draw(image).ellipse((10,10,90,90),outline='black',width=3);image.save(path)
            setup=poetry_setup();font=ROOT/'data/graphics.txt'
            original,_=convert_file(path,'',setup,font);model=LineEditor(original)
            model.add([[80,90],[300,160]]);edited=copy.deepcopy(model.scene)
            result,report=convert_file(path,'',setup,font,edited_scene=edited)
            self.assertEqual(result['paths'],edited['paths']);self.assertTrue(report['manual_line_edits'])
            self.assertTrue(report['conversion']['trace_metrics_exclude_manual_edits'])
            work=compose('',result,setup,font);save_bundle(work,folder/'export',report)
            self.assertEqual((folder/'export/导入原图.png').read_bytes(),path.read_bytes())
            self.assertEqual(compose('',work['scene'],setup,font)['strokes'],work['strokes'])


if __name__=='__main__':unittest.main()
