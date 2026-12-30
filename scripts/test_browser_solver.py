"""Independent Python/Node parity checks for the offline linkage solver."""
import copy
import json
import math
import shutil
import subprocess
import unittest
from pathlib import Path

import numpy as np

from linkage import (GeometryError, check_pose, circle_line, circles, guide_frame,
                     rotation, solve, unit)


ROOT = Path(__file__).resolve().parents[1]
BRIDGE = r"""
const fs=require('fs'), solver=require(process.argv[1]);
const calls=JSON.parse(fs.readFileSync(0,'utf8'),(k,v)=>v&&v.$number?Number(v.$number):v);
const out=calls.map(c=>{try{
  let v;
  if(c.op==='pose'){const p=solver.solve(c.model,c.angle);v={points:p,check:solver.checkPose(c.model,p)};}
  else if(c.op==='solve')v=solver.solve(c.model,c.angle);
  else if(c.op==='checkPose')v=solver.checkPose(c.model,c.points);
  else v=solver[c.op](...c.args);
  return {value:v};
}catch(e){return {error:{name:e.name,code:e.code||null}};}});
process.stdout.write(JSON.stringify(out));
"""


def jsonable(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, (float, np.floating)) and not math.isfinite(value):
        return {'$number': 'NaN' if math.isnan(value) else 'Infinity' if value > 0 else '-Infinity'}
    return value


def node_calls(calls):
    node = shutil.which('node')
    if not node:
        raise RuntimeError('Node.js is required to verify the browser solver')
    result = subprocess.run([node, '-e', BRIDGE, str(ROOT/'assets/linkage-solver.js')],
                            input=json.dumps(jsonable(calls), allow_nan=False), text=True,
                            capture_output=True, check=True, timeout=90)
    return json.loads(result.stdout)


def expected(call):
    if call['op'] in ('pose', 'solve'):
        points = solve(call['model'], call['angle'])
        if call['op'] == 'solve':
            return points
        residual, margins = check_pose(call['model'], points)
        return {'points': points, 'check': {'maximumResidual': residual, 'margins': margins}}
    if call['op'] == 'checkPose':
        points = {k: np.asarray(v, float) for k, v in call['points'].items()}
        residual, margins = check_pose(call['model'], points)
        return {'maximumResidual': residual, 'margins': margins}
    if call['op'] == 'guideFrame':
        guide, points = call['args']
        origin, axis = guide_frame(guide, {k: np.asarray(v, float) for k, v in points.items()})
        return {'origin': origin, 'axis': axis}
    primitive = {'circles': circles, 'circleLine': circle_line, 'unit': unit, 'rotation': rotation}
    return primitive[call['op']](*call['args'])


def models():
    paths = sorted((ROOT/'references/examples').glob('*.json'))
    paths.append(ROOT/'docs/verified-example/model.json')
    return [(path, json.loads(path.read_text())) for path in paths]


class BrowserSolverParity(unittest.TestCase):
    def compare(self, calls):
        actual = node_calls(calls)
        self.assertEqual(len(actual), len(calls))
        for call, result in zip(calls, actual):
            with self.subTest(op=call['op'], angle=call.get('angle')):
                try:
                    reference = jsonable(expected(call))
                except GeometryError as error:
                    self.assertEqual(result.get('error', {}).get('code'), error.code)
                    continue
                self.assertNotIn('error', result, result)
                self.assert_close(reference, result['value'])

    def assert_close(self, expected_value, actual):
        if isinstance(expected_value, dict):
            self.assertEqual(set(expected_value), set(actual))
            for name, value in expected_value.items():
                self.assert_close(value, actual[name])
        else:
            np.testing.assert_allclose(actual, expected_value, atol=2e-10, rtol=1e-12)

    def test_all_models_arbitrary_angles_and_cycle_seam(self):
        rng = np.random.default_rng(271828)
        angles = [0., 1e-8, -1e-8, 360.-1e-8, 360., 360.+1e-8, 720., -360., 721.37]
        angles.extend(rng.uniform(-720, 1080, 51).tolist())
        self.compare([{'op': 'pose', 'model': m, 'angle': a} for _, m in models() for a in angles])

    def test_shuffled_dependencies_and_transformed_geometry(self):
        rng = np.random.default_rng(314159)
        transform, offset = rotation(.713), np.array([123.7, -84.25])
        calls = []
        for _, original in models():
            model = copy.deepcopy(original)
            model['fixed'] = {k: (transform@v+offset).tolist() for k, v in model['fixed'].items()}
            for step in model['plan']:
                if step['op'] == 'rotate':
                    step['local'] = (transform@step['local']).tolist()
                if step['op'] in ('circle_line', 'project'):
                    step['q'] = (transform@step['q']+offset).tolist()
                    step['v'] = (transform@step['v']).tolist()
            for guide in model.get('guides', []):
                if 'origin' in guide:
                    guide['origin'] = (transform@guide['origin']+offset).tolist()
                    guide['axis'] = (transform@guide['axis']).tolist()
            rng.shuffle(model['plan'])
            calls.extend({'op': 'pose', 'model': model, 'angle': a} for a in [17.231, 88.889, 192.347, 359.873])
        self.compare(calls)

    def test_independent_primitives_and_guide_frames(self):
        calls = []
        for branch in [-1, 1]:
            calls.extend([{'op': 'circles', 'args': [[1, 2], [5, 3], 4, 3, branch]},
                          {'op': 'circleLine', 'args': [[3, 4], 7, [-2, 1], [2, 3], branch]}])
        calls += [{'op': 'rotation', 'args': [value]} for value in [0., .713, -7.1]]
        calls += [{'op': 'unit', 'args': [[-3, 4]]},
                  {'op': 'guideFrame', 'args': [{'origin': [4, 5], 'axis': [-3, 4]}, {}]},
                  {'op': 'guideFrame', 'args': [{'origin_point': 'A', 'through_point': 'B'}, {'A': [1, 2], 'B': [4, 6]}]}]
        self.compare(calls)

    def test_singular_unreachable_and_invalid_models(self):
        calls = [{'op': 'circles', 'args': args} for args in [
            [[0, 0], [2, 0], 2, 2, 0], [[0, 0], [2, 0], 0, 2, 1],
            [[0, 0], [0, 0], 2, 2, 1], [[0, 0], [4, 0], 2, 2, 1],
            [[0, 0], [5, 0], 2, 2, 1], [[0, 0], [1, 0], 4, 2, 1]]]
        calls += [{'op': 'circleLine', 'args': args} for args in [
            [[0, 0], 2, [0, 0], [0, 0], 1], [[0, 0], 2, [0, 2], [1, 0], 1],
            [[0, 0], 2, [0, 3], [1, 0], 1], [[0, 0], -1, [0, 0], [1, 0], 1],
            [[0, 0], 2, [0, 0], [1, 0], None]]]
        bad_models = [
            {'fixed': {'A': [float('nan'), 0]}, 'plan': []},
            {'fixed': {'A': [0, 0]}, 'plan': [{'op': 'rotate', 'out': 'A', 'origin': 'A', 'local': [1, 0]}]},
            {'fixed': {}, 'plan': [{'op': 'rotate', 'out': 'B', 'origin': 'missing', 'local': [1, 0]}]},
            {'fixed': {}, 'plan': [{'op': 'unknown', 'out': 'X'}]},
            {'fixed': {'A': [0, 0], 'B': [0, 0]}, 'plan': [{'op': 'rigid', 'out': 'C', 'origin': 'A', 'known': 'B', 'target_local': [1, 1]}]}]
        calls += [{'op': 'solve', 'model': model, 'angle': 13.7} for model in bad_models]
        self.compare(calls)

    def test_finite_guides_residuals_and_failure_codes(self):
        guide = {'point': 'P', 'origin': [0, 0], 'axis': [1, 0], 'lo': -5, 'hi': 5,
                 'sleeve_length': 2, 'hole_width': 3, 'rod_width': 2}
        model = {'fixed': {'P': [0, 0]}, 'plan': [], 'guides': [guide]}
        calls = [{'op': 'checkPose', 'model': model, 'points': {'P': point}} for point in [[0, 0], [4, 0], [4.1, 0], [0, .25]]]
        narrow = copy.deepcopy(model); narrow['guides'][0]['hole_width'] = 2
        calls.append({'op': 'checkPose', 'model': narrow, 'points': {'P': [0, 0]}})
        moving = copy.deepcopy(model)
        moving['guides'][0].update({'origin_point': 'A', 'through_point': 'B'})
        calls += [{'op': 'checkPose', 'model': moving, 'points': points} for points in
                  [{'A': [0, 0], 'B': [0, 2], 'P': [0, 3]}, {'A': [0, 0], 'B': [0, 0], 'P': [0, 3]}]]
        self.compare(calls)


if __name__ == '__main__':
    unittest.main()
