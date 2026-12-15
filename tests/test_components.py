from io import BytesIO
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import av
from PIL import Image

from imagegen.components import download, profile_from_probe, remove_legacy
from imagegen.export_worker import render
from imagegen.material_search.visual_review import check_candidate


class ComponentsTests(TestCase):
    def test_hardware_profiles(self):
        for name in ('AMD Radeon','Intel Arc',''):
            self.assertEqual(profile_from_probe([{'Name':name}],[])['export'],'cpu')
        self.assertEqual(profile_from_probe([], [('RTX','560.20',8192)])['export'],'cpu')
        self.assertEqual(profile_from_probe([], [('RTX','616.92',3072)])['voice'],'cpu')
        self.assertEqual(profile_from_probe([], [('RTX','616.92',8192)])['voice'],'cuda')

    def test_verified_range_resume(self):
        data=b'123456789'
        class Response(BytesIO):
            status=206
            headers={'Content-Range':'bytes 3-8/9'}
        def opener(request, timeout):
            self.assertEqual(request.get_header('Range'),'bytes=3-')
            return Response(data[3:])
        with TemporaryDirectory() as temp:
            path=Path(temp)/'model.bin'
            path.with_suffix('.bin.part').write_bytes(data[:3])
            spec={'url':'https://example.invalid/model','sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)}
            download(spec,path,opener=opener)
            self.assertEqual(path.read_bytes(),data)
            path.unlink()
            class Corrupt(BytesIO):
                status=200
                headers={}
            with self.assertRaises(OSError):
                download(spec,path,opener=lambda *_a,**_k:Corrupt(b'x'*len(data)),attempts=1)
            self.assertFalse(path.exists())

    def test_slow_download_reconnects_and_resumes(self):
        data=bytes(range(200))*1000  # 200 KB, read in 256 KB chunks -> one chunk per connection
        ticks=iter(range(0,10**6,61))
        ranges=[]
        def opener(request, timeout):
            start=int((request.get_header('Range') or 'bytes=0-')[6:-1])
            ranges.append(start)
            end=min(start+50000,len(data))
            class Response(BytesIO):
                status=206 if start else 200
                headers={'Content-Range':f'bytes {start}-{len(data)-1}/{len(data)}'}
            return Response(data[start:end])
        with TemporaryDirectory() as temp, patch('builtins.print'):
            path=Path(temp)/'model.bin'
            spec={'url':'https://example.invalid/model','sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)}
            download(spec,path,opener=opener,attempts=2,clock=lambda:next(ticks))
            self.assertEqual(path.read_bytes(),data)
            self.assertEqual([0,50000,100000,150000],ranges)

    def test_deletion_cannot_escape_allowlist(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            old=root/'backends/models/qwen3-vl'
            keep=root/'data'
            old.mkdir(parents=True)
            keep.mkdir()
            (keep/'keep').touch()
            with self.assertRaises(ValueError):
                remove_legacy(root,['data'])
            remove_legacy(root,['backends/models/qwen3-vl'])
            self.assertFalse(old.exists())
            self.assertTrue((keep/'keep').is_file())

    def test_visual_review_only_after_opt_in_and_key(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            Image.new('RGB',(44,28)).save(root/'preview.jpg')
            settings={}
            db=SimpleNamespace(one=lambda *_:{'project_id':'p','thumbnail_path':'preview.jpg'})
            service=SimpleNamespace(root=root,settings=lambda:settings,db=db)
            candidate={'provider':'local_library','external_id':'preview'}
            req={'project_id':'p','quote':'Город'}
            with patch('imagegen.material_search.visual_review.gemini_verdict',return_value={'semantic_status':'matched'}) as api:
                self.assertEqual(check_candidate(service,candidate,req)['semantic_status'],'needs_review')
                settings['gemini_visual_review']=True
                self.assertEqual(check_candidate(service,candidate,req)['semantic_status'],'needs_review')
                api.assert_not_called()
                settings['google_api_key']='fixture'
                self.assertEqual(check_candidate(service,candidate,req)['semantic_status'],'matched')
                api.assert_called_once()

    def test_explicit_cpu_export_includes_effect_and_caption_with_no_cuda(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            Image.new('RGB',(320,180),'teal').save(root/'frame.png')
            service=SimpleNamespace(root=root,asset=lambda _:{'path':'frame.png'})
            document={'clips':[{'edit_clip_id':'a','media_type':'image','source_image_asset_id':'x',
                                'trim_in_ms':0,'trim_out_ms':600,'framing':'fill'}],
                      'transitions':[],'audio_tracks':[],'visual_effects':{'film_frame':75},
                      'titles':[{'id':'t','kind':'place','text':'Порт','subtitle':'','style':'glass',
                                 'start_ms':0,'duration_ms':500}]}
            output=root/'output.mp4'
            with patch('imagegen.components.installed_profile',return_value={'export':'cpu'}), patch(
                    'imagegen.gpu_pixels.cuda',side_effect=AssertionError('CUDA called in CPU export')):
                render(service,document,output,lambda *_:None,lambda:False,size=(320,180))
            with av.open(str(output)) as clip:
                self.assertGreaterEqual(len(list(clip.decode(video=0))),14)
