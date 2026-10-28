import base64
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from writer3.codex_provider import generated_image,list_models,inference_failure,executable
from writer3.poetry_ai import AISettings
from writer3.poetry_media import ImageSettings,effective_roles


class CodexProviderTests(unittest.TestCase):
    def test_desktop_launch_finds_installed_native_cli_without_inherited_path(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()/'output') as folder:
            native=Path(folder)/'OpenAI/Codex/bin/installed-build/codex.exe'
            native.parent.mkdir(parents=True);native.write_bytes(b'fixture')
            with patch('writer3.codex_provider.shutil.which',return_value=None),patch.dict('os.environ',{'LOCALAPPDATA':folder}):
                self.assertEqual(Path(executable()),native)

    def test_failure_classification_keeps_private_response_out_of_ui(self):
        for raw,expected in (
            ('rate_limit exceeded private-secret','限流'),
            ('unable to open database file private-secret','不可写'),
            ('model_not_found private-secret','模型不可用'),
            ('network connection failed private-secret','连接中断')):
            result=inference_failure(raw,exit_code=1)
            self.assertIn(expected,result)
            self.assertNotIn('private-secret',result)

    def test_catalog_pagination_filters_hidden_and_keeps_server_order(self):
        requests=[]
        class Server:
            def __init__(self,*args):pass
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def rpc(self,method,params):
                requests.append((method,dict(params)))
                if method=='modelProvider/capabilities/read':return {'imageGeneration':True}
                if not params.get('cursor'):
                    return {'data':[{'model':'second','isDefault':False},{'model':'hidden','hidden':True}], 'nextCursor':'page2'}
                return {'data':[{'model':'first','isDefault':True},{'model':'second'}], 'nextCursor':None}
        with tempfile.TemporaryDirectory(dir=Path.cwd()/'output') as folder,patch('writer3.codex_provider.AppServer',Server):
            catalog=list_models(folder)
        self.assertEqual([m['model'] for m in catalog['models']],['second','first'])
        self.assertEqual(requests[1][1]['cursor'],'page2')
        self.assertTrue(catalog['capabilities']['imageGeneration'])

    def test_native_image_requires_real_bytes_and_composites_transparency(self):
        out=io.BytesIO();Image.new('RGBA',(8,8),(0,0,0,0)).save(out,format='PNG')
        item={'result':base64.b64encode(out.getvalue()).decode()}
        with tempfile.TemporaryDirectory(dir=Path.cwd()/'output') as folder:
            data=generated_image(item,folder)
            with Image.open(io.BytesIO(data)) as image:self.assertEqual(image.getpixel((0,0)),(255,255,255))
            with self.assertRaises(ValueError):generated_image({'result':'Here is your image'},folder)
            with self.assertRaises(ValueError):generated_image({'result':'','savedPath':str(Path(folder).parent/'outside.png')},folder)

    def test_selected_codex_model_handles_both_roles_without_overwriting_api_profiles(self):
        selected=AISettings('codex-cli://local','selected-model','',True,16384,'codex_cli')
        image=ImageSettings('https://example.test/v1','api-image','image-secret',edits=False)
        vision=AISettings('https://example.test/v1','api-vision','vision-secret')
        actual_image,actual_vision=effective_roles(selected,image,vision)
        self.assertEqual(actual_image.model,'selected-model')
        self.assertEqual(actual_image.auth_mode,'codex_cli')
        self.assertEqual(actual_image.api_key,'')
        self.assertIs(actual_vision,selected)
        self.assertTrue(actual_image.edits)
        self.assertEqual(image.api_key,'image-secret')
        self.assertEqual(vision.model,'api-vision')


if __name__=='__main__':unittest.main()
