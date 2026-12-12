"""Matched tabletop transfer trials for the published rigid worktop observations."""
import hashlib
import json
import math
from pathlib import Path

from .worktop_fit import worktop_fit


ACTOR = '/World/box/Asset/Body'
STEPS = 240
SEED = 42


def select_body(manifest, xy, edge):
    for row in worktop_fit(*xy, edge)['matches']:
        if (manifest['profile_id'] == row['profile_id'] and manifest['source_ref'] == row['source_ref']
                and manifest['source_sha256'] == row['source_model_sha256']
                and manifest['parameters'] == row['prepared_parameters']):
            return row
    raise ValueError('expected a published rigid body with matching preparation and adequate worktop margins')


def _track(result, xy, edge, supported):
    if (any(result[k] is not False for k in ('partial', 'samples_truncated', 'contacts_truncated',
                                             'contact_geometry_incomplete'))
            or result['actual_physics_steps'] != STEPS or result['requested_physics_steps'] != STEPS
            or len(result['samples']) != STEPS or result['observation_interval_steps'] != 1
            or result['seed'] != SEED):
        raise ValueError('incomplete or unexpected run')
    contacts = {'table': 0, 'floor': 0}
    margin, linear, angular = math.inf, 0., 0.
    frames = [result['initial_observation'], *result['samples']]
    for i, frame in enumerate(frames):
        box = frame['bounds']['box']
        p = frame['positions'][ACTOR]
        q = frame['orientations_wxyz'][ACTOR]
        if (frame['physics_steps'] != i or not math.isclose(frame['simulation_time_s'], i/60, abs_tol=1e-6)
                or any(len(v) != n or any(type(x) not in (int, float) or not math.isfinite(x) for x in v)
                       for v, n in ((p, 3), (q, 4), (box['min'], 3), (box['max'], 3)))
                or any(lo >= hi for lo, hi in zip(box['min'], box['max']))
                or not math.isclose(math.hypot(*q), 1., abs_tol=1e-5)):
            raise ValueError('invalid sample geometry or clock')
        margin = min(margin, *(xy[k]/2 - abs(box[key][k]) for key in ('min', 'max') for k in range(2)))
        if not i:
            continue
        for event in frame['contact_pairs']:
            for name in contacts:
                if set(event['actor_paths']) == {ACTOR, '/World/' + name}:
                    if type(event['count']) is not int or event['count'] <= 0:
                        raise ValueError('invalid contact count')
                    contacts[name] += event['count']
        if i > STEPS - 120:
            previous = frames[i-1]
            linear = max(linear, 60 * math.dist(p, previous['positions'][ACTOR]))
            other = previous['orientations_wxyz'][ACTOR]
            cosine = abs(sum(a*b for a, b in zip(q, other))) / (math.hypot(*q) * math.hypot(*other))
            angular = max(angular, 120 * math.acos(min(1., cosine)))
    start = frames[0]['bounds']['box']
    checks = {
        'centered_drop': (abs(start['min'][2] - .9525) <= 1e-5 and
                          all(abs(start['min'][k] + start['max'][k]) <= 1e-5 for k in range(2))),
        'direct_support_only': (contacts['table'] > 0 and contacts['floor'] == 0 if supported
                                else contacts['floor'] > 0 and contacts['table'] == 0),
        'rest_height': abs(box['min'][2] - (.72 if supported else 0)) <= .012,
        'settled': linear <= .03 and angular <= .3,
    }
    if supported:
        checks['inside_edges'] = margin >= edge
    else:
        checks['below_table'] = box['max'][2] < .65
    return dict(checks=checks, contact_counts=contacts, final_bottom_m=box['min'][2],
                min_xy_margin_m=margin, max_linear_m_s=linear, max_angular_rad_s=angular)


def evaluate_pair(positive, control, xy, edge):
    worktop_fit(*xy, edge)  # apply the same units and finite range checks
    for key in ('positions', 'orientations_wxyz', 'bounds'):
        if positive['initial_observation'][key] != control['initial_observation'][key]:
            raise ValueError('unmatched initial state')
    a = _track(positive, xy, edge, True)
    b = _track(control, xy, edge, False)
    return dict(passed=all(a['checks'].values()) and all(b['checks'].values()), positive=a, control=b)


def check_matched(positive, control):
    """Only the table collider may differ in the two frozen scene inputs."""
    from ..verification.articulated_asset_two_joint_pair import _normalize

    scenes, locks = [], []
    for root, enabled in ((positive, True), (control, False)):
        scene = _normalize(json.loads((root/'spec.json').read_text()), root)
        for key in ('scene_id', 'revision', 'requests'):
            scene.pop(key, None)
        if scene['objects']['table'].pop('collision') is not enabled:
            raise ValueError('wrong table condition')
        scenes.append(scene)
        locks.append(json.loads((root/'run-lock.json').read_text()))
    fields = ('runtime_version', 'runtime_python_sha256', 'physics_device', 'physics_dt_s',
              'worker_code_sha256', 'asset_lock_sha256', 'seed', 'requested_physics_steps')
    if (locks[0]['run_id'] == locks[1]['run_id'] or scenes[0] != scenes[1]
            or any(locks[0][key] != locks[1][key] for key in fields)):
        raise ValueError('unmatched frozen inputs or runtime')


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_pair(binding, output, xy=(.48, .4), edge=.02):
    """Create two immutable scenes from the same measured placement."""
    from .. import jobs
    from ..physics_binding import validate_asset_binding
    from ..scene import SceneStore
    from ..workflows import wait_job

    manifest = validate_asset_binding(binding['asset_binding'], require_dynamic=True, asset_path=binding['asset_path'])
    row = select_body(manifest, xy, edge)
    root = Path(output).resolve()
    root.mkdir(parents=True, exist_ok=True)
    identity = dict(manifest_sha256=binding['asset_binding']['manifest_sha256'], xy=list(xy), edge=edge,
                    path=str(root), recipe='simscene.worktop_transfer.v1')
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, allow_nan=False).encode()).hexdigest()
    marker = root / 'request.json'
    if not marker.exists():
        with marker.open('x') as f:
            json.dump(identity, f)
    if json.loads(marker.read_text()) != identity:
        raise ValueError('use a separate output for a changed trial')
    store = SceneStore()
    directories, evidence = [], {}
    for label in ('positive', 'control'):
        name = 'drop_' + digest[:20] + '_' + label
        store.open(name)
        operations = [
            {'op': 'add', 'id': 'floor', 'object': dict(kind='box', size=[3., 3., .1],
                                                       position=[0, 0, -.05], collision=True)},
            {'op': 'add', 'id': 'table', 'object': dict(kind='box', size=[*xy, .07],
                                                       position=[0, 0, .685], collision=label == 'positive')},
            {'op': 'add', 'id': 'box', 'object': dict(kind='asset', dynamic=True, position=[0, 0, 1],
                    orientation_wxyz=row['pose_wxyz'], asset_binding=binding['asset_binding'],
                    asset_path=binding['asset_path'])},
            {'op': 'place_on', 'id': 'box', 'support': 'table', 'gap_m': .2325},
            {'op': 'set_observation', 'observation': dict(sample_interval_steps=1, strict_start=True,
                                                         record_contact_pairs=True)},
        ]
        store.apply(name, 0, name, operations)
        scene = store.get(name)
        if scene['revision'] != 1:
            raise ValueError('trial scene was edited')
        expected = hashlib.sha256(json.dumps(scene, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        job = jobs.start(name, STEPS, SEED, request_id=name)
        job_id = job['job_id']
        receipt = root / (label + '.json')
        if not receipt.exists():
            wait_job(job_id, receipt, 900)
        saved = json.loads(receipt.read_text())
        if (saved['job_id'] != job_id or saved['run_id'] != job['run_id'] or saved['state'] != 'completed'
                or not saved['exit_code_observed'] or saved['exit_code'] != 0
                or not jobs.verify_lock(job_id)['passed'] or not jobs.verify_evidence(job_id)['passed']):
            raise ValueError(f'{label} job {job_id} did not finish with intact evidence')
        directory = Path(jobs.status(job_id)['result_file']).parent
        lock = json.loads((directory/'run-lock.json').read_text())
        if (lock['source_scene_sha256'] != expected or lock['job_id'] != job_id
                or lock['run_id'] != job['run_id'] or lock['physics_device'] != 'cpu'):
            raise ValueError('unexpected run identity or physics configuration')
        directories.append(directory)
        evidence[label] = dict(job_id=job_id, run_id=job['run_id'], runtime=lock['runtime_version'],
                               result_sha256=_sha(directory/'result.json'), lock_sha256=_sha(directory/'run-lock.json'))
    check_matched(*directories)
    results = [json.loads((root_dir/'result.json').read_text()) for root_dir in directories]
    report = dict(schema=identity['recipe'], worktop_xy_m=list(xy), edge_clearance_m=edge, source_ref=row['source_ref'],
                  source_sha256=row['source_model_sha256'], manifest_sha256=identity['manifest_sha256'],
                  evidence=evidence, **evaluate_pair(*results, xy, edge))
    (root/'pair.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    return report
