import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image,ImageDraw

from writer3.image_import import convert_file,decode_raster,raster_scene
from writer3.poetry import compose,poetry_setup,save_bundle

ROOT=Path(__file__).resolve().parents[1]


class RasterImportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name);self.setup=poetry_setup();self.font=ROOT/'data/graphics.txt'

    def drawing(self):
        image=Image.new('RGB',(512,512),'white');draw=ImageDraw.Draw(image)
        draw.line((80,260,430,260),fill='black',width=5)
        draw.rectangle((100,100,350,400),outline='black',width=4)
        return image

    def save(self,image,name='source.png',**options):
        path=self.folder/name;image.save(path,**options);return path

    def convert(self,path,**options):
        return convert_file(path,'',self.setup,self.font,smoothing=0,resolution=512,**options)

    def binary(self,report,key='binary'):
        with Image.open(io.BytesIO(report['_assets_bytes'][key])) as image:return image.copy()

    def noisy(self):
        image=self.drawing();d=ImageDraw.Draw(image)
        d.point((20,20),fill='black')
        d.rectangle((30,30,31,31),fill='black')
        d.rectangle((40,40,42,42),fill='black')
        return self.save(image)

    def test_all_common_formats_import_and_export_exact_original_bytes(self):
        for extension,format in (('png','PNG'),('jpg','JPEG'),('jpeg','JPEG'),('JPG','JPEG'),
                                 ('jpe','JPEG'),('bmp','BMP'),('webp','WEBP'),('gif','GIF'),
                                 ('tif','TIFF'),('tiff','TIFF')):
            with self.subTest(extension=extension):
                path=self.save(self.drawing(),'sample.'+extension,format=format)
                scene,report=self.convert(path)
                self.assertTrue(scene['paths']);self.assertFalse(report['network_used'])
                self.assertEqual(report['conversion']['decoded_format'],format)
                work=compose('',scene,self.setup,self.font)
                output=self.folder/('out_'+extension);save_bundle(work,output,report)
                self.assertEqual((output/('导入原图.'+extension.lower())).read_bytes(),path.read_bytes())
                restored,_=self.convert(output/('导入原图.'+extension.lower()))
                self.assertEqual(restored,scene)

    def test_jpeg_exif_orientation_is_applied_to_preview_and_tracing(self):
        image=Image.new('RGB',(300,180),'white');ImageDraw.Draw(image).line((20,40,270,40),fill='black',width=4)
        exif=Image.Exif();exif[274]=6
        path=self.save(image,'rotated.jpg',exif=exif)
        _,report=self.convert(path)
        self.assertEqual(report['conversion']['original_size'],[180,300])
        self.assertEqual(Image.open(io.BytesIO(report['_assets_bytes']['source'])).size,(180,300))

    def test_cmyk_jpeg_and_transparent_webp_decode(self):
        for mode,extension in (('CMYK','jpg'),('RGBA','webp')):
            image=self.drawing().convert(mode)
            if mode=='RGBA':
                image.putalpha(image.convert('L').point(lambda value:255 if value<128 else 0))
            _,report=self.convert(self.save(image,'mode.'+extension))
            self.assertTrue(report['conversion']['original_size'])
            self.assertEqual(report['conversion']['alpha_background'],'white')

    def test_animated_gif_and_multipage_tiff_use_first_frame_and_report_it(self):
        for extension in ('gif','tiff'):
            path=self.save(self.drawing(),'multi.'+extension,save_all=True,
                           append_images=[Image.new('RGB',(512,512),'black')])
            scene,report=self.convert(path)
            self.assertTrue(scene['paths'])
            self.assertEqual(report['conversion']['frame_count'],2)
            self.assertEqual(report['conversion']['imported_frame'],0)
            self.assertTrue(any('第一帧' in issue['message'] for issue in report['quality']['issues']))

    def test_recognition_threshold_changes_gray_line_detection(self):
        image=self.drawing();ImageDraw.Draw(image).line((80,460,430,460),fill=(205,205,205),width=3)
        path=self.save(image)
        _,low=self.convert(path,threshold=180);_,high=self.convert(path,threshold=220)
        self.assertEqual(self.binary(low).getpixel((200,460)),255)
        self.assertEqual(self.binary(high).getpixel((200,460)),0)
        self.assertEqual(high['import_options']['threshold'],220)

    def test_denoise_is_opt_in_and_area_threshold_is_inclusive(self):
        path=self.noisy()
        _,off=self.convert(path)
        _,small=self.convert(path,remove_noise=True,noise_area=4)
        _,large=self.convert(path,remove_noise=True,noise_area=9)
        self.assertEqual(off['conversion']['deleted_components'],0)
        self.assertNotIn('binary_before',off['_assets_bytes'])
        self.assertEqual(small['conversion']['denoise']['components_removed'],2)
        self.assertEqual(small['conversion']['denoise']['pixels_removed'],5)
        self.assertEqual(large['conversion']['denoise']['components_removed'],3)
        self.assertEqual(large['conversion']['denoise']['pixels_removed'],14)
        self.assertEqual(self.binary(small).getpixel((40,40)),0)
        self.assertEqual(self.binary(large).getpixel((40,40)),255)
        self.assertEqual(self.binary(large).getpixel((200,260)),0)
        self.assertEqual(self.binary(small,'binary_before').tobytes(),self.binary(off).tobytes())
        self.assertEqual(small['conversion']['joined_gaps'],0)

    def test_diagonal_pixels_are_one_component_for_noise_filter(self):
        image=self.drawing();draw=ImageDraw.Draw(image)
        draw.point((20,20),fill='black');draw.point((30,30),fill='black');draw.point((31,31),fill='black')
        _,report=self.convert(self.save(image),remove_noise=True,noise_area=1)
        self.assertEqual(report['conversion']['denoise']['components_removed'],1)
        self.assertEqual(self.binary(report).getpixel((30,30)),0)
        self.assertEqual(self.binary(report).getpixel((31,31)),0)

    def test_edge_mode_uses_same_noise_filter(self):
        scene,report=self.convert(self.noisy(),mode='edges',remove_noise=True,noise_area=50)
        self.assertTrue(scene['paths'])
        self.assertGreater(report['conversion']['denoise']['components_removed'],0)
        self.assertEqual(report['conversion']['import_mode'],'edges')

    def test_reconversion_options_and_comparison_assets_survive_resave(self):
        scene,report=self.convert(self.noisy(),threshold=200,remove_noise=True,noise_area=9)
        work=compose('',scene,self.setup,self.font)
        save_bundle(work,self.folder/'one',report);save_bundle(work,self.folder/'two')
        saved=work['generation']
        self.assertTrue(saved['import_options']['remove_noise'])
        self.assertEqual(saved['import_options']['noise_area'],9)
        for key in ('source','traced','binary_before','binary','original_png'):
            self.assertTrue(Path(saved['assets'][key]).is_file())
        self.assertEqual(len(set(saved['assets'].values())),5)

    def test_all_removed_bad_parameters_and_corrupt_file_fail_clearly(self):
        image=Image.new('RGB',(100,100),'white');ImageDraw.Draw(image).rectangle((20,20,21,21),fill='black')
        path=self.save(image)
        with self.assertRaisesRegex(ValueError,'去杂点后没有'):self.convert(path,remove_noise=True,noise_area=4)
        for options in ({'noise_area':0},{'noise_area':1_000_001},{'noise_area':True},{'remove_noise':'yes'}):
            with self.subTest(options=options),self.assertRaises(ValueError):self.convert(path,**options)
        broken=self.folder/'broken.jpg';broken.write_bytes(b'not a jpeg')
        with self.assertRaisesRegex(ValueError,'损坏'):self.convert(broken)

    def test_cached_decode_matches_preview_and_preserves_source_between_updates(self):
        data=self.noisy().read_bytes();decoded=decode_raster(data)
        original=decoded[0].tobytes()
        for threshold,noise_area in ((180,4),(220,9)):
            options=dict(mode='centerline',threshold=threshold,smoothing=0,resolution=512,remove_noise=True,noise_area=noise_area)
            cached=raster_scene(data,'',decoded=decoded,**options)
            uncached=raster_scene(data,'',**options)
            self.assertEqual(cached,uncached)
            self.assertEqual(decoded[0].tobytes(),original)
            self.assertIn('traced',cached[2])

    def test_preview_and_final_conversion_use_identical_binary_and_paths(self):
        path=self.noisy();data=path.read_bytes()
        options=dict(mode='centerline',threshold=220,smoothing=0,resolution=512,remove_noise=True,noise_area=9)
        scene,conversion,assets=raster_scene(data,'',decoded=decode_raster(data),**options)
        final,report=convert_file(path,'',self.setup,self.font,**options)
        self.assertEqual(scene,final);self.assertEqual(conversion,report['conversion'])
        for key in ('binary','binary_before','traced'):
            with Image.open(io.BytesIO(assets[key])) as before,Image.open(io.BytesIO(report['_assets_bytes'][key])) as after:
                self.assertEqual(before.tobytes(),after.tobytes())


if __name__=='__main__':unittest.main()
