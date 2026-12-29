"""Run with Python: preview-blender-smoke.py /path/to/Blender. Disposable real renders."""
import argparse
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from render_modules import blender


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('blender')
    executable = parser.parse_args().blender
    with tempfile.TemporaryDirectory(prefix='queuetie-preview-smoke-') as temporary:
        root = Path(temporary)
        for engine in ('CYCLES', 'BLENDER_EEVEE'):
            project = root / (engine + '.blend')
            setup = f'''
import bpy
s = bpy.context.scene
if {engine!r} == 'CYCLES':
    s.render.engine = 'CYCLES'
else:
    engines = s.render.bl_rna.properties['engine'].enum_items.keys()
    s.render.engine = 'BLENDER_EEVEE' if 'BLENDER_EEVEE' in engines else 'BLENDER_EEVEE_NEXT'
s.render.resolution_x = 128
s.render.resolution_y = 96
s.render.resolution_percentage = 50
s.cycles.samples = 16
s.cycles.device = 'CPU'
s.cycles.use_layer_samples = 'BOUNDED'
s.view_layers[0].samples = 32
s.eevee.taa_render_samples = 16
bpy.ops.wm.save_as_mainfile(filepath={str(project)!r})
'''
            subprocess.run([executable, '-b', '--factory-startup', '--disable-autoexec',
                            '--python-exit-code', '1', '--python-expr', setup], check=True,
                           stdout=subprocess.DEVNULL)
            original = project.read_bytes()
            for batch in (False, True):
                work = root / (engine + ('-batch' if batch else '-single'))
                work.mkdir()
                assets = dict(preview=dict(resolution=dict(type='relative', value=50),
                                           samples=dict(type='fixed', value=2)))
                command = (blender.batch_args(executable, project, work, [1, 2], 'PNG', 'SCENE', assets=assets)
                           if batch else blender.render_args(executable, project, work, 1, 'preview', 'SCENE', assets=assets))
                # Verify actual in-memory quality after overrides and before rendering.
                check = '''
import bpy
s = bpy.context.scene
assert (s.render.resolution_x, s.render.resolution_y, s.render.resolution_percentage) == (32,24,100)
if s.render.engine == 'CYCLES':
    assert s.cycles.samples == 2 and s.view_layers[0].samples == 2
else:
    assert s.eevee.taa_render_samples == 2
'''
                index = next(i for i, value in enumerate(command) if value.startswith('PREVIEW_SETTINGS =')) + 1
                command[index:index] = ['--python-exit-code', '1', '--python-expr', check]
                with (work / 'render.log').open('w+') as log:
                    result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=90)
                    if result.returncode:
                        log.seek(0)
                        raise RuntimeError(log.read()[-6000:])
                for frame in ([1, 2] if batch else [1]):
                    dimensions = struct.unpack('>II', (work / f'frame_{frame:04d}.png').read_bytes()[16:24])
                    assert dimensions == (32, 24), dimensions
                assert project.read_bytes() == original
                print(engine, 'batch' if batch else 'single', 'passed: dimensions, samples, unchanged source', flush=True)


if __name__ == '__main__':
    main()
