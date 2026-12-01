"""Verify one sealed showroom run against its showroom mechanism and payload cases."""
import argparse
import hashlib
from itertools import combinations
import json
import math
from pathlib import Path

from simscene.evidence_integrity import verify as verify_evidence_lock
from simscene.physics_binding import validate_asset_binding
from simscene.run_integrity import verify as verify_input_lock
from simscene.verification import articulated_asset_smoke as single
from simscene.verification import articulated_asset_two_joint as double
from simscene.verification.drawer_payload_pair import moving_contact_steps, payload_corners_local, corners_within

GROUPS = {'drawer': ('drawer', 'payload'), 'scissors': ('scissors',), 'microwave': ('microwave',)}


def load(path):
    return json.loads(Path(path).read_bytes())


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def union(bounds):
    rows = list(bounds)
    return {'min': [min(row['min'][axis] for row in rows) for axis in range(3)],
            'max': [max(row['max'][axis] for row in rows) for axis in range(3)]}


def x_gaps(boxes):
    return {f'{left}:{right}': boxes[right]['min'][0] - boxes[left]['max'][0]
            for left, right in combinations(GROUPS, 2)}


def drawer_payload(run, case):
    frames = [run['initial_observation'],*run['samples']]
    bounds = case['drawer_payload']
    joint = case['component_cases']['drawer']['objects']['drawer']
    path, body, housing, box = joint['joint_path'],joint['child_body'],joint['parent_body'],'/World/payload'
    start, stop = bounds['motion_steps']
    opening = frames[start:stop+1]
    first, last = opening[0],opening[-1]
    drawer_travel = last['native_joint_positions'][path]-first['native_joint_positions'][path]
    box_travel = sum((b-a)*axis for a,b,axis in zip(first['positions'][box],last['positions'][box],bounds['opening_world_axis']))
    contact_steps = moving_contact_steps(frames,box,body,path,[start,stop])
    inside = []
    for frame in opening:
        corners = payload_corners_local(frame['positions'][box],frame['orientations_wxyz'][box],
                     frame['positions'][body],frame['orientations_wxyz'][body],bounds['collider_bounds_local'])
        inside.append(corners_within(corners,bounds['support_bounds_local']))
    checks = {'minimum_drawer_travel':drawer_travel >= bounds['min_drawer_travel_m'],
              'payload_co_travel':box_travel >= drawer_travel * bounds['min_payload_fraction'],
              'moving_native_contact':len(contact_steps) >= bounds['min_moving_contact_steps'],
              'inside_all_motion_samples':all(inside)}
    return {'passed':all(checks.values()),'checks':checks,'drawer_travel_m':drawer_travel,'box_projected_travel_m':box_travel,
            'moving_contact_count':len(contact_steps),'moving_contact_steps':contact_steps,'in_region_samples':sum(inside),
            'motion_samples':len(inside),'housing_world_drift_m':max(math.dist(first['positions'][housing], frame['positions'][housing]) for frame in opening)}


def verify_run(directory):
    directory = directory.resolve()
    lock = load(directory/'run-lock.json')
    frozen = directory/'acceptance-case.json'
    case = load(frozen)
    if case.get('schema') != 'simscene.neoworld_showroom.v1' or case.get('schema_version') != 1:
        raise ValueError('unsupported frozen showroom case')
    lock_check = verify_input_lock(directory)
    evidence_check = verify_evidence_lock(directory)
    run = load(directory/'result.json')
    spec = load(directory/'spec.json')
    checks = {'case_pinned':digest(frozen)==lock['acceptance_case_sha256'],
              'input_lock':lock_check['passed'],'evidence_lock':evidence_check['passed'] and evidence_check['partial'] is False,
              'physics_config':lock['seed']==case['seed']==run['seed'] and run['actual_physics_steps']==case['steps']
                 and lock['physics_dt_s']==case['physics_dt_s'] and lock['physics_device']==case['physics_device'],
              'native_bindings_pinned':run['body_bindings']==lock['body_bindings']}
    components = {}
    for role, per_role in case['component_cases'].items():
        obj = spec['objects'][role]
        original = per_role['objects'][role]
        binding = obj['asset_binding']
        manifest = validate_asset_binding(binding,require_dynamic=True,asset_path=obj['asset_path'])
        profile = 'articulated_prop_v2' if role=='microwave' else 'articulated_prop_v1'
        checked = (manifest['profile_id']==profile and manifest['source_ref']==original['source_ref']
                   and binding['manifest_sha256']==original['prepared_manifest_sha256']
                   and obj['mechanism']==case['mechanisms'][role]['commands']
                   and obj['position']==case['mechanisms'][role]['position'])
        checks[role+'_selection_commands_and_pose_pinned'] = checked
        if role=='microwave':
            double._pin_manifest(manifest,run['body_bindings'][role],role)
        components[role] = (double if role=='microwave' else single).evaluate(run,per_role)
        checks[role+'_motion_case_passed'] = components[role]['passed']
    for name, expected in case['furniture'].items():
        obj = spec['objects'][name]
        binding = obj['asset_binding']
        manifest = validate_asset_binding(binding,require_dynamic=False,asset_path=obj['asset_path'])
        checks[name+'_visual_selection_pinned'] = (
            obj.get('asset_physics','preserve')=='preserve' and expected['role']=='visual_only'
            and obj['dynamic'] is False and name not in run['body_bindings']
            and manifest['profile_id']==expected['profile_id'] and manifest['source_ref']==expected['source_ref']
            and binding['manifest_sha256']==expected['prepared_manifest_sha256'])
    boxes = {role:union([case['prior_transformed_initial_bounds_m'][name] for name in names]+
                         [frame['bounds'][name] for frame in run['samples'] for name in names])
             for role,names in GROUPS.items()}
    actual_gaps = x_gaps(boxes)
    checks['observed_station_x_separation'] = all(gap>=case['minimum_station_x_clearance_m'] for gap in actual_gaps.values())
    contact_groups = {name:role for role,names in GROUPS.items() for name in names}
    contact_groups.update({'scissors_shelf':'scissors', **{name:'visual_only' for name in case['furniture']}})
    cross_contacts=set()
    for frame in run['samples']:
        for pair in frame.get('contact_pairs',[]):
            a,b=pair['body_ids']
            g1,g2=contact_groups.get(a),contact_groups.get(b)
            if (g1 and g2 and g1!=g2) or 'visual_only' in (g1,g2):
                cross_contacts.add(tuple(sorted((a,b))))
    checks['no_recorded_cross_station_or_furniture_contacts'] = not cross_contacts
    box = drawer_payload(run,case)
    checks['independent_drawer_payload'] = box['passed']
    return {'schema':'simscene.neoworld_showroom_observation.v1','passed':all(checks.values()),'checks':checks,
            'components':components,'drawer_payload':box,'observed_swept_world_bounds_m':boxes,
            'observed_station_x_gaps_m':actual_gaps,'cross_station_contacts':sorted(cross_contacts),
            'scope':'Single combined positive CPU run. Prior negative controls remain individual cases. Visual furniture has no support claim.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = verify_run(args.run)
    with args.output.open('x', encoding='utf8') as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write('\n')
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
