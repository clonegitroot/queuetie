"""Preview settings, isolated destinations and production promotion."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from urllib.error import HTTPError

from render_modules import blender
from render_modules.preview import DEFAULTS, reserve_output, settings, validate_presets
import test_farm as farm_fixture


class PreviewSettingsTest(unittest.TestCase):
    def apply(self, engine, quality, layer_samples=128, policy="USE"):
        import sys
        from unittest.mock import patch
        scene = SimpleNamespace(render=SimpleNamespace(engine=engine, resolution_x=1920, resolution_y=1080,
            resolution_percentage=50), cycles=SimpleNamespace(samples=128, use_layer_samples=policy),
            eevee=SimpleNamespace(taa_render_samples=64),
            view_layers=[SimpleNamespace(samples=layer_samples, use_layer_samples='USE')], node_tree=None)
        with patch.dict(sys.modules, bpy=SimpleNamespace(context=SimpleNamespace(scene=scene))):
            exec(blender.PREVIEW_SCRIPT, dict(PREVIEW_SETTINGS=quality))
        return scene

    def test_relative_fixed_and_mixed_settings_on_both_engines(self):
        quarter = {k:v for k,v in DEFAULTS[1].items() if k != 'name'}
        scene = self.apply('CYCLES', quarter, 256)
        self.assertEqual((scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage), (240,135,100))
        self.assertEqual((scene.cycles.samples, scene.view_layers[0].samples), (32,64))
        bounded = self.apply('CYCLES', quarter, 256, policy='BOUNDED')
        self.assertEqual((bounded.cycles.samples, bounded.view_layers[0].samples), (32,32))
        ignored = self.apply('CYCLES', quarter, 256, policy='IGNORE')
        self.assertEqual((ignored.cycles.samples, ignored.view_layers[0].samples, ignored.cycles.use_layer_samples), (32,256,'IGNORE'))
        scene = self.apply('BLENDER_EEVEE_NEXT', quarter)
        self.assertEqual(scene.eevee.taa_render_samples, 16)
        mixed = dict(resolution=dict(type='relative',value=50), samples=dict(type='fixed',value=7))
        scene = self.apply('CYCLES', mixed)
        self.assertEqual((scene.render.resolution_x, scene.cycles.samples, scene.view_layers[0].samples), (480,7,7))
        fixed = dict(resolution=dict(type='fixed',width=640,height=360), samples=dict(type='relative',value=25))
        scene = self.apply('BLENDER_EEVEE', fixed)
        self.assertEqual((scene.render.resolution_x,scene.render.resolution_y,scene.eevee.taa_render_samples), (640,360,16))
        with self.assertRaises(RuntimeError): self.apply('BLENDER_WORKBENCH', quarter)

    def test_validation_rejects_malformed_and_unbounded_values(self):
        for value in (None, {}, dict(resolution=dict(type='relative',value=True), samples=dict(type='fixed',value=2)),
                      dict(resolution=dict(type='relative',value=101), samples=dict(type='fixed',value=2))):
            with self.assertRaises(ValueError): settings(value)
        with self.assertRaises(ValueError): validate_presets([DEFAULTS[0], DEFAULTS[0]])

    def test_concurrent_reservations_preserve_prefix_and_existing_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)/'shot'
            folder.mkdir(); final = folder/'beauty_####.png'; final.write_bytes(b'production')
            with ThreadPoolExecutor(max_workers=8) as pool:
                paths = list(pool.map(lambda _:reserve_output(str(final)), range(8)))
            self.assertEqual(len(set(paths)), 8)
            self.assertEqual(final.read_bytes(), b'production')
            self.assertTrue(all(Path(p).name == final.name for p in paths))
            self.assertTrue((folder.with_name('shot_prev_08')).is_dir())
            with self.assertRaises(ValueError):
                reserve_output(str(folder)+'/', allowed_root=folder)

    def test_old_workers_are_excluded_and_preview_assignment_validated(self):
        from lan import supports_execution, validate_assignment, WORKER_PROTOCOL
        worker = dict(formats=['PNG'],batched=True,shared_assets=True,version='',protocol=WORKER_PROTOCOL)
        self.assertFalse(supports_execution(worker,'','PNG',False,preview=True))
        self.assertTrue(supports_execution(dict(worker,preview_renders=True),'','PNG',False,preview=True))
        task = dict(token='a'*32,scene='scene.blend',frame=1,mode='preview',format='PNG',protocol=WORKER_PROTOCOL)
        with self.assertRaises(ValueError): validate_assignment(task)
        task['assets'] = dict(preview={k:v for k,v in DEFAULTS[1].items() if k != 'name'})
        validate_assignment(task)


class PreviewWorkflowTest(unittest.TestCase):
    # Reuse the disposable manager fixture without inheriting the farm suite.
    setUp = farm_fixture.FarmTest.setUp
    start_manager = farm_fixture.FarmTest.start_manager
    process = farm_fixture.FarmTest.process
    stop_process = staticmethod(farm_fixture.FarmTest.stop_process)
    request = farm_fixture.FarmTest.request
    job = farm_fixture.FarmTest.job
    until = farm_fixture.FarmTest.until

    def test_preview_creation_promotion_presets_and_restart(self):
        self.request('/workstation?action=pause', 'workstation')
        production = self.root/'renders'/'shot'
        production.mkdir(parents=True)
        marker = production/'unrelated.png'; marker.write_bytes(b'production')
        quality = {k:v for k,v in DEFAULTS[1].items() if k != 'name'}
        original = self.request('/jobs','submit',name='Draft fixture',start=1,end=4,output=str(production)+'/')['id']
        preview = self.request('/requeue','requeue',id=original,start=1,end=4,mode='preview',preview=json.dumps(quality))['id']
        self.assertEqual(self.job(original)['state'],'Queued')
        job = self.job(preview)
        self.assertEqual(job['mode'],'preview')
        self.assertEqual(job['total'],4)
        self.assertEqual(job['preview']['settings'],quality)
        destination = job['output_path']
        self.assertEqual(Path(destination).name,'shot_prev')
        values = [dict(name='My draft',resolution=quality['resolution'],samples=dict(type='fixed',value=7))]
        self.request('/preview-presets','presets',presets=json.dumps(values))
        self.assertEqual(self.request('/preview-presets')['presets'], values)
        with self.assertRaises(HTTPError) as conflict:
            self.request('/preview-presets','presets',presets=json.dumps(DEFAULTS),expected=json.dumps(DEFAULTS))
        self.assertEqual(conflict.exception.code,409)
        conflict.exception.close()
        self.assertEqual(self.job(preview)['preview']['settings'],quality)
        self.stop_process(self.manager)
        self.manager = self.start_manager()
        self.assertEqual(self.job(preview)['output_path'],destination)
        self.assertEqual(self.job(preview)['preview']['settings'],quality)
        again = self.request('/requeue','requeue',id=original,start=1,end=4,mode='preview',preview=json.dumps(quality))['id']
        self.assertEqual(Path(self.job(again)['output_path']).name,'shot_prev_02')
        promoted = self.request('/requeue','requeue',id=preview,start=1,end=4,mode='full')['id']
        self.assertEqual(self.job(promoted)['mode'],'full')
        self.assertIsNone(self.job(promoted)['preview'])
        self.assertEqual(self.job(promoted)['output_path'],str(production)+'/')
        self.assertEqual(self.job(preview)['state'],'Queued')
        self.assertEqual(marker.read_bytes(),b'production')
        self.assertEqual((self.root/'queue'/original/'scene.blend').read_bytes(),b'disposable test scene')
        with self.assertRaises(HTTPError):
            self.request('/jobs','submit',name='Invalid draft',start=1,end=4,mode='preview',output=str(production)+'/')

    def test_preview_restart_keeps_published_bytes_and_rejects_stale_worker(self):
        from urllib.request import Request, urlopen
        from render_modules.colorbars import render_image
        self.stop_process(self.manager)
        # Only replace Blender's destination inspection. Exercise real grants,
        # receipts, publication, restart and HTTP worker authorization.
        bootstrap = '''
import queuetie
from pathlib import Path
def inspect(executable, scene, frames, output_format, destination, work, active, shutdown):
    return {str(frame): str(Path(destination) / f"frame_{frame:04d}.png") for frame in frames}
queuetie.inspect_destinations = inspect
queuetie.main()
'''
        self.manager = self.start_manager(bootstrap=bootstrap)
        self.request('/workstation?action=pause', 'workstation')
        quality = {k:v for k,v in DEFAULTS[1].items() if k != 'name'}
        identifier = self.request('/jobs','submit',name='Recovery draft',start=1,end=2,batch_size=1,
            output=str(self.root/'renders'/'recovery')+'/',mode='preview',preview=json.dumps(quality))['id']
        metadata = dict(renderer='blender', device_policy=True, protocol=2, adapter_api=3, platform='macos',
                        version='5.2.3',formats=['PNG'],batch=False,shared_assets=True,preview_renders=True)
        def worker(path='/claim', data=None, preview=True):
            headers = {'Authorization':'Bearer '+self.key, 'X-Queuetie-Worker':'preview-recovery',
                       'X-Queuetie-Metadata':json.dumps(dict(metadata,preview_renders=preview))}
            with urlopen(Request(self.worker_url+path,data=data,headers=headers),timeout=5) as response:
                return json.load(response) if response.status == 200 else None
        self.assertIsNone(worker(preview=False))
        first = self.until(worker)
        self.assertEqual(first['mode'],'preview')
        self.assertEqual(first['assets']['preview'],quality)
        worker('/frame/'+first['token'],render_image(16,16,1))
        destination = Path(self.job(identifier)['output_path'])
        published = destination/'frame_0001.png'
        self.until(published.is_file)
        previous = published.read_bytes(), published.stat().st_mtime_ns
        stale = self.until(worker)
        self.assertEqual(stale['frame'],2)
        self.stop_process(self.manager)
        self.manager = self.start_manager(bootstrap=bootstrap)
        with self.assertRaises(HTTPError) as rejected:
            worker('/frame/'+stale['token'],render_image(16,16,99))
        self.assertEqual(rejected.exception.code,410)
        rejected.exception.close()
        resumed = self.until(worker)
        self.assertEqual(resumed['frame'],2)
        self.assertEqual(resumed['assets']['preview'],quality)
        worker('/frame/'+resumed['token'],render_image(16,16,2))
        self.until(lambda:self.job(identifier)['state']=='Complete')
        self.assertEqual((published.read_bytes(),published.stat().st_mtime_ns),previous)
        self.assertEqual((destination/'frame_0002.png').read_bytes(),render_image(16,16,2))
