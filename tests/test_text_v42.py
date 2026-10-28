import ast
import copy
import json
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

from writer3.poetry_ai import AISettings,generate_scene
from writer3.text_v42 import SYSTEM_PROMPT,CREATIVE_DIRECTIONS,overlap_with_new,paper_context
from writer3.poetry import check_glyphs,layout_parameters,poetry_setup

ROOT=Path(__file__).resolve().parents[1]


class Text42Tests(unittest.TestCase):
    def setUp(self):
        self.cfg=AISettings('http://localhost/v1','fixture')
        self.scene={'schema':'poetry-scene/1','poem':'春','description':'山水整幅线描',
            'paths':[{'label':'山','commands':[['M',100,400],['C',300,80,500,100,800,400]]},
                     {'label':'水','commands':[['M',100,450],['L',900,450]]},
                     {'label':'岸','commands':[['M',200,500],['L',800,500]]}]}

    @unittest.skipUnless((ROOT.parent/'版本来源/4.2原件/writer3/poetry_ai.py').is_file(), '缺少仓库外4.2历史原件，未执行提示词比对')
    def test_prompt_and_composition_directions_match_the_attached_42_archive(self):
        path=ROOT.parent/'版本来源/4.2原件/writer3/poetry_ai.py'
        tree=ast.parse(path.read_text('utf-8-sig'))
        values={n.targets[0].id:ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign)
                and isinstance(n.targets[0],ast.Name) and n.targets[0].id in ('SYSTEM_PROMPT','CREATIVE_DIRECTIONS')}
        self.assertEqual(SYSTEM_PROMPT,values['SYSTEM_PROMPT'])
        self.assertEqual(CREATIVE_DIRECTIONS,values['CREATIVE_DIRECTIONS'])

    def test_direct_generation_needs_neither_image_nor_vision_service(self):
        seen=[]
        def transport(settings,messages,left):
            seen.append(copy.deepcopy(messages));return json.dumps(self.scene)
        with patch('writer3.poetry_media.image_request',side_effect=AssertionError('不应请求图像')):
            result,report=generate_scene('春',self.cfg,transport=transport)
        self.assertEqual(result,self.scene);self.assertEqual(len(seen),1)
        self.assertEqual(seen[0][0]['content'],SYSTEM_PROMPT)
        self.assertEqual(report['strategy_source'],'4.2')
        self.assertEqual(report['ai_budget_seconds'],540)
        self.assertEqual(report['deadline_seconds'],600)
        self.assertFalse(report['quality']['aesthetic_verified'])

    def test_invalid_json_retry_has_no_old_artwork_rejected_draft_or_instruction(self):
        old=copy.deepcopy(self.scene);old['description']='OLD_PRIVATE_MARKER'
        new=copy.deepcopy(self.scene);new['paths'][1]['commands'][-1][1]=850
        calls=[]
        def transport(settings,messages,left):
            calls.append(copy.deepcopy(messages));return 'REJECTED_DRAFT_MARKER' if len(calls)==1 else json.dumps(new)
        _,report=generate_scene('春',self.cfg,transport=transport,avoid_scene=old)
        self.assertFalse(report['old_scene_sent']);self.assertEqual(len(calls),2)
        for messages in calls:
            payload=json.loads(messages[-1]['content'])
            self.assertEqual(payload['operation'],'new_artwork');self.assertNotIn('revision',payload)
            self.assertFalse(any(m['role']=='assistant' for m in messages))
            self.assertNotIn('OLD_PRIVATE_MARKER',json.dumps(messages))
        self.assertNotIn('REJECTED_DRAFT_MARKER',json.dumps(calls[1]))
        self.assertNotEqual(json.loads(calls[0][-1]['content'])['composition_direction'],json.loads(calls[1][-1]['content'])['composition_direction'])

    def test_revision_retry_keeps_only_original_scene_and_explicit_instruction(self):
        calls=[]
        def transport(settings,messages,left):
            calls.append(copy.deepcopy(messages));return '{}' if len(calls)==1 else json.dumps(self.scene)
        _,report=generate_scene('春',self.cfg,transport=transport,previous_scene=self.scene,instruction='调整水纹')
        self.assertTrue(report['old_scene_sent']);self.assertEqual(len(calls),2)
        for messages in calls:
            self.assertEqual([m['role'] for m in messages],['system','assistant','user'])
            self.assertEqual(json.loads(messages[1]['content']),self.scene)
            self.assertEqual(json.loads(messages[-1]['content'])['revision'],'调整水纹')

    def test_persistent_wrong_poem_is_rejected_after_one_repair(self):
        bad=copy.deepcopy(self.scene);bad['poem']='夏'
        transport=Mock(return_value=json.dumps(bad))
        with self.assertRaisesRegex(ValueError,'两次校验'):
            generate_scene('春',self.cfg,transport=transport)
        self.assertEqual(transport.call_count,2)

    def test_prompt_upper_limit_is_enforced_instead_of_old_schema_limit(self):
        bad=copy.deepcopy(self.scene)
        bad['paths']=[{'label':str(i),'commands':[['M',100,25+i*8],['L',900,25+i*8]]} for i in range(66)]
        transport=Mock(return_value=json.dumps(bad))
        with self.assertRaisesRegex(ValueError,'65笔'):
            generate_scene('春',self.cfg,transport=transport)
        self.assertEqual(transport.call_count,2)

    def test_prompt_command_budget_is_enforced(self):
        bad=copy.deepcopy(self.scene)
        commands=[['M',100,100]]+[['L',200+i,100+i] for i in range(199)]
        bad['paths']=[{'label':str(i),'commands':copy.deepcopy(commands)} for i in range(6)]
        with self.assertRaisesRegex(ValueError,'1000个命令'):
            generate_scene('春',self.cfg,transport=lambda *a:json.dumps(bad))

    def test_bezier_control_point_margin_is_enforced(self):
        bad=copy.deepcopy(self.scene);bad['paths'][0]['commands'][1][1]=20
        with self.assertRaisesRegex(ValueError,'25单位边距'):
            generate_scene('春',self.cfg,transport=lambda *a:json.dumps(bad))

    def test_small_old_scene_does_not_falsely_reject_a_larger_new_drawing(self):
        old=copy.deepcopy(self.scene)
        new=copy.deepcopy(old)
        new['paths'] += [{'label':str(i),'commands':[['M',50,30+i*15],['L',500+i,30+i*15]]} for i in range(10)]
        result,report=generate_scene('春',self.cfg,avoid_scene=old,transport=lambda *a:json.dumps(new))
        self.assertEqual(result,new);self.assertEqual(report['attempts'],1)
        self.assertTrue(report['quality']['adoptable'])
        self.assertLess(report['old_scene_overlap'],.7)

    def test_different_canvas_is_not_compared_as_the_same_geometry(self):
        old=copy.deepcopy(self.scene);old['schema']='poetry-scene/2'
        self.assertIsNone(overlap_with_new(self.scene,old))

    def test_precancelled_request_never_contacts_provider(self):
        cancel=threading.Event();cancel.set();transport=Mock()
        with self.assertRaisesRegex(ValueError,'取消'):
            generate_scene('春',self.cfg,cancel=cancel,transport=transport)
        transport.assert_not_called()

    def test_private_paper_scale_uses_the_lower_painting_frame(self):
        glyphs=check_glyphs('春',ROOT/'data/graphics.txt')
        layout=layout_parameters('春',poetry_setup(),glyphs)
        context=paper_context('春',layout);calls=[]
        def transport(settings,messages,left):
            calls.append(messages);return json.dumps(self.scene)
        _,report=generate_scene('春',self.cfg,design_context=context,transport=transport)
        self.assertEqual(report['quality']['machine']['paper_scale_mm_per_unit'],context['paper_scale'])
        self.assertNotIn('paper_scale',json.dumps(calls))
        self.assertEqual(report['text_regions_sent'],0)


if __name__=='__main__':unittest.main()
