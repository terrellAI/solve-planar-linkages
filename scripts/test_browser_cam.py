"""Compare the browser cam solver with the original Python Cam implementation."""
import importlib.util
import json
import math
import shutil
import subprocess
import unittest
from pathlib import Path

import numpy as np

from cam import Cam
from linkage import GeometryError
from test_browser_solver import jsonable


ROOT = Path(__file__).resolve().parents[1]
BRIDGE = r"""
const fs=require('fs'),solver=require(process.argv[1]);
const calls=JSON.parse(fs.readFileSync(0,'utf8'),(k,v)=>v&&v.$number?Number(v.$number):v);
process.stdout.write(JSON.stringify(calls.map(c=>{try{
  return {value:c.op==='profile'?solver.profile(c.config,c.step):c.op==='stroke'?solver.stroke(c.law,c.angle):solver.pose(c.config,c.angle)};
}catch(e){return {error:{name:e.name,code:e.code||null}};}})));
"""


def node_calls(calls):
    node = shutil.which('node')
    if not node:
        raise RuntimeError('Node.js is required to verify the browser cam solver')
    result = subprocess.run([node, '-e', BRIDGE, str(ROOT/'assets/cam-solver.js')],
                            input=json.dumps(jsonable(calls), allow_nan=False), text=True,
                            capture_output=True, check=True, timeout=90)
    return json.loads(result.stdout)


def load_stroke(path):
    spec = importlib.util.spec_from_file_location('independent_stroke_' + path.parent.name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.stroke


STANDARD = {'type': 'harmonic', 'lift': 30, 'rise': 180, 'high_dwell': 30, 'return': 90, 'low_dwell': 60}
DOCUMENTED = {'type': 'harmonic', 'lift': 20, 'rise': 60, 'high_dwell': 20, 'return': 40, 'low_dwell': 240}


def config(law=None, offset=0, direction='clockwise'):
    return {'base_radius': 40, 'offset': offset, 'direction': direction, 'law': dict(STANDARD if law is None else law)}


def python_stroke(law):
    if law == STANDARD:
        return load_stroke(ROOT/'references/examples/cam/stroke.py')
    if law == DOCUMENTED:
        return load_stroke(ROOT/'docs/cam-example/stroke.py')
    if law['type'] == 'zero':
        return lambda a: 0.
    if law['type'] == 'sampled':
        return lambda a: float(np.interp(a, law['angles'], law['values']))
    if law['type'] == 'jump-test':
        return lambda a: 10. if 100 < a < 200 else 0.
    if law['type'] == 'harmonic':
        def stroke(a):
            h, rise, high, fall = (law[key] for key in ('lift', 'rise', 'high_dwell', 'return'))
            if a < rise:
                return h/2*(1-math.cos(math.pi*a/rise))
            if a < rise+high:
                return h
            if a < rise+high+fall:
                return h/2*(1+math.cos(math.pi*(a-rise-high)/fall))
            return 0.
        return stroke
    raise ValueError('unsupported test law')


def python_cam(data):
    return Cam(python_stroke(data['law']), data['base_radius'], data.get('offset', 0), data.get('direction', 'clockwise'))


class BrowserCamParity(unittest.TestCase):
    def assert_close(self, reference, actual):
        if isinstance(reference, dict):
            self.assertEqual(set(reference), set(actual))
            for name, value in reference.items():
                self.assert_close(value, actual[name])
        else:
            np.testing.assert_allclose(actual, reference, atol=3e-12, rtol=1e-13)

    def compare_poses(self, configs, angles):
        calls = [{'op': 'pose', 'config': data, 'angle': a} for data in configs for a in angles]
        actual = node_calls(calls)
        self.assertEqual(len(actual), len(calls))
        for call, result in zip(calls, actual):
            with self.subTest(config=call['config'], angle=call['angle']):
                try:
                    reference = python_cam(call['config']).pose(call['angle'])
                except GeometryError as error:
                    self.assertEqual(result.get('error', {}).get('code'), error.code)
                except ValueError:
                    self.assertEqual(result.get('error', {}).get('name'), 'ValueError')
                else:
                    self.assertNotIn('error', result, result)
                    self.assert_close(reference, result['value'])

    def test_original_30mm_and_documented_20mm_all_offsets_and_directions(self):
        rng = np.random.default_rng(161803)
        angles = [0., 1e-9, 60., 80., 120., 180., 210., 300., 360.-1e-9, 360.]
        angles.extend(rng.uniform(0, 360, 50).tolist())
        configs = [config(law, e, direction) for law in [STANDARD, DOCUMENTED] for e in [0, -10, 10]
                   for direction in ['clockwise', 'counterclockwise']]
        self.compare_poses(configs, angles)

    def test_zero_stroke_with_offsets_and_both_directions(self):
        self.compare_poses([config({'type': 'zero'}, e, direction) for e in [0, -10, 10]
                            for direction in ['clockwise', 'counterclockwise']], [0., .123, 90., 137.531, 270., 359.999, 360.])

    def test_sampled_stroke_matches_numpy_interp_and_end_extrapolation(self):
        laws = [{'type': 'sampled', 'angles': [20, 41.3, 120.7, 280], 'values': [3, 11, 1.7, 2]},
                {'type': 'sampled', 'angles': [0, 90, 180, 270, 360], 'values': [0, 7, 20, 3, 0]},
                {'type': 'sampled', 'angles': [180], 'values': [4]}]
        angles = [0., 19.9, 20., 40.03, 41.3, 59.999, 120.7, 180., 279.9, 280., 340.7, 360.]
        self.compare_poses([config(law, e) for law in laws for e in [-10, 0, 10]], angles)
        calls = [{'op': 'stroke', 'law': law, 'angle': a} for law in laws for a in angles]
        for call, result in zip(calls, node_calls(calls)):
            self.assert_close(python_stroke(call['law'])(call['angle']), result['value'])

    def test_profiles_include_zero_and_360_with_nondividing_steps(self):
        calls = [{'op': 'profile', 'config': config(law, e, direction), 'step': step}
                 for law in [STANDARD, DOCUMENTED] for e in [-10, 10]
                 for direction in ['clockwise', 'counterclockwise'] for step in [.5, .7, 137]]
        for call, result in zip(calls, node_calls(calls)):
            with self.subTest(config=call['config'], step=call['step']):
                cam = python_cam(call['config'])
                angles = np.linspace(0, 360, math.ceil(360/call['step'])+1)
                reference = [cam.pose(a)['profile'] for a in angles]
                self.assert_close(reference, result['value'])
                self.assert_close(cam.pose(0)['profile'], result['value'][0])
                self.assert_close(cam.pose(360)['profile'], result['value'][-1])

    def test_jump_boundaries_do_not_wrap_or_smooth(self):
        self.compare_poses([config({'type': 'jump-test'}, e, direction) for e in [0, -10, 10]
                            for direction in ['clockwise', 'counterclockwise']],
                           [0., 99.999999, 100., 100.000001, 137.3, 199.999999, 200., 200.000001, 360.])

    def test_invalid_parameters_and_angles_match_python_errors(self):
        invalid = [dict(config(), base_radius=0), dict(config(), base_radius=-40),
                   dict(config(), base_radius=10, offset=10), dict(config(), base_radius=10, offset=-11),
                   dict(config(), base_radius=float('nan')), dict(config(), offset=float('inf')),
                   dict(config(), direction='invalid')]
        self.compare_poses(invalid, [13.7])
        self.compare_poses([config()], [-1., 360.1, float('nan'), float('inf')])
        calls = [{'op': 'profile', 'config': config(), 'step': step} for step in [0, -1, 361, float('nan')]]
        for result in node_calls(calls):
            self.assertEqual(result.get('error', {}).get('name'), 'ValueError')

    def test_negative_nonfinite_strokes_and_invalid_law_data(self):
        self.compare_poses([config(dict(STANDARD, lift=-2)),
                            config({'type': 'sampled', 'angles': [0, 360], 'values': [-1, -1]}),
                            config({'type': 'sampled', 'angles': [0, 360], 'values': [float('nan'), float('nan')]})], [90.])
        laws = [dict(STANDARD, rise=0), dict(STANDARD, low_dwell=61),
                {'type': 'sampled', 'angles': [], 'values': []},
                {'type': 'sampled', 'angles': [0, 0], 'values': [0, 1]},
                {'type': 'sampled', 'angles': [1, 0], 'values': [0, 1]},
                {'type': 'sampled', 'angles': [0, 360], 'values': [0]}, {'type': 'unknown'}]
        for result in node_calls([{'op': 'pose', 'config': config(law), 'angle': 90.} for law in laws]):
            self.assertEqual(result.get('error', {}).get('name'), 'ValueError')


if __name__ == '__main__':
    unittest.main()
