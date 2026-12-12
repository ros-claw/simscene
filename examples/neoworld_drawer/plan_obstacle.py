"""Place a marker outside a loaded drawer's sweep and verify matched physics."""
import argparse
import hashlib
import json
import math
from pathlib import Path

from simscene import jobs
from simscene.layout_synthesis import plan_layout
from simscene.placement import bounds
from simscene.recipes.cases import freeze_case
from simscene.recipes.io import resolve_operations
from simscene.recipes.motion_keepouts import check_motion_clearance
from simscene.scene import SceneStore
from simscene.workflows import wait_job

if __package__:
    from .check import verify_pair
else:
    from check import verify_pair


HERE = Path(__file__).resolve().parent
OWNER = dict(owner_id='drawer', profile_id='neoworld_drawer_v1', payload_id='payload')
GAP = .035
STEPS = 540


def observe_clearance(result, marker):
    """Compare the stationary marker to recorded whole-asset and cargo AABBs."""
    if (len(result['samples']) != STEPS or any(result[k] is not False for k in (
            'partial', 'samples_truncated', 'contacts_truncated', 'contact_geometry_incomplete'))):
        raise ValueError('incomplete clearance track')
    minimum = math.inf
    touched = any('/World/marker' in key.split('|') for key in result['body_contact_counts'])
    for i, frame in enumerate(result['samples'], 1):
        if frame['physics_steps'] != i:
            raise ValueError('missing or reordered steps')
        touched |= any('/World/marker' in pair['actor_paths'] for pair in frame['contact_pairs'])
        for name in ('drawer', 'payload'):
            box = frame['bounds'][name]
            if any(not math.isfinite(box[key][k]) or box['min'][k] >= box['max'][k]
                   for key in ('min', 'max') for k in range(3)):
                raise ValueError('invalid recorded geometry')
            gap = max(max(box['min'][k] - marker['max'][k], marker['min'][k] - box['max'][k])
                      for k in range(3))
            minimum = min(minimum, gap)
    return dict(passed=not touched and minimum >= GAP, min_gap_m=minimum, marker_contact=touched, steps=STEPS)


def run(bindings, out):
    out.mkdir(exist_ok=True, parents=True)
    selections = json.loads((HERE/'assets.lock.json').read_text())['assets']
    case = freeze_case(json.loads((HERE/'case.json').read_text()), bindings, selections)['case']
    store = SceneStore()
    prefix = 'sweep_' + hashlib.sha256(str(out.resolve()).encode()).hexdigest()[:16]
    directories, trials = [], {}
    for label in ('positive', 'control'):
        recipe = 'recipe.json' if label == 'positive' else 'recipe-control.json'
        operations = resolve_operations(json.loads((HERE/recipe).read_text()), bindings, selections=selections)
        # Preserve the physical configuration. Skip presentation, lights and cameras.
        ops = [op for op in operations if op.get('id') in ('floor', 'drawer', 'payload')
               or op['op'] == 'set_observation']
        floor = next(op['object'] for op in ops if op.get('id') == 'floor')
        floor['support_surfaces'] = {'front': dict(min_xy=[-.43, -.42], max_xy=[.43, -.22],
                                                   z_m=.0125, exclude=[])}
        ops.append(dict(op='add', id='marker', object=dict(kind='box', size=[.07]*3,
                                                          position=[0, -.33, .035], collision=True)))
        name = prefix + '_' + label
        store.open(name)
        store.apply(name, 0, 'setup', ops)
        receipt = out/(label + '-wait.json')
        plan_file = out/(label + '-plan.json')
        scene = store.get(name)
        if scene['revision'] == 1:
            conflict = check_motion_clearance(scene, **OWNER, object_ids=['marker'], clearance_m=GAP)
            if conflict['status'] != 'conflict':
                raise ValueError('initial placement should block the drawer')
            plan = plan_layout(scene, ['marker'], 'floor', support_surface='front', relations=[],
                               motion_owners=[OWNER], clearance_m=GAP)
            plan_file.write_text(json.dumps(plan, indent=2) + '\n')
        plan = json.loads(plan_file.read_text())
        store.apply(name, 1, 'place', plan['operations'])
        scene = store.get(name)
        if scene['revision'] != 2 or check_motion_clearance(
                scene, **OWNER, object_ids=['marker'], clearance_m=GAP)['status'] != 'clear':
            raise ValueError('unexpected revision or remaining conflict')
        job = jobs.start(name, STEPS, seed=42, case=case, request_id=name)
        if not receipt.exists():
            wait_job(job['job_id'], receipt, 900)
        saved = json.loads(receipt.read_text())
        if (saved['job_id'] != job['job_id'] or saved['state'] != 'completed'
                or not saved['exit_code_observed'] or saved['exit_code'] != 0):
            raise ValueError('drawer simulation did not complete')
        path = Path(jobs.status(job['job_id'])['result_file'])
        directory = path.parent
        lock = json.loads((directory/'run-lock.json').read_text())
        expected = hashlib.sha256(json.dumps(scene, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        if lock['source_scene_sha256'] != expected or lock['run_id'] != job['run_id']:
            raise ValueError('changed scene or mismatched job')
        marker = bounds(scene['objects']['marker'], scene, 'marker')
        observation = observe_clearance(json.loads(path.read_text()), marker)
        trials[label] = dict(observation, run_id=job['run_id'], plan_sha256=plan['plan_sha256'],
                             marker_bounds_m=marker, result_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        directories.append(directory)
    physical = verify_pair(*directories)
    report = dict(trials=trials, clearance_m=GAP, physical_pair=physical,
                  passed=physical['passed'] and all(row['passed'] for row in trials.values()))
    (out/'clearance.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bindings', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = run(json.loads(args.bindings.read_text()), args.output)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
