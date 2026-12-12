import copy

import pytest

from simscene.recipes.worktop_transfer import ACTOR, evaluate_pair, select_body


def result(table):
    height, support = (.72, '/World/table') if table else (0., '/World/floor')

    def frame(i):
        z = height if i >= 20 else .9525
        return dict(physics_steps=i, simulation_time_s=i/60,
                    positions={ACTOR: [0, 0, z+.02]}, orientations_wxyz={ACTOR: [1, 0, 0, 0]},
                    bounds={'box': {'min': [-.05, -.06, z], 'max': [.05, .06, z+.04]}},
                    contact_pairs=[dict(actor_paths=[ACTOR, support], count=1)] if i == 20 else [])

    return dict(partial=False, samples_truncated=False, contacts_truncated=False, contact_geometry_incomplete=False,
                actual_physics_steps=240, requested_physics_steps=240, seed=42, observation_interval_steps=1,
                initial_observation=frame(0), samples=[frame(i) for i in range(1, 241)])


def test_pair_requires_both_direct_contacts_and_matched_input():
    a, b = result(True), result(False)
    assert evaluate_pair(a, b, [.48, .40], .02)['passed']
    assert not evaluate_pair(a, a, [.48, .40], .02)['passed']
    a['samples'][19]['contact_pairs'] = []
    assert not evaluate_pair(a, b, [.48, .40], .02)['passed']
    b['initial_observation']['positions'][ACTOR][1] += .01
    with pytest.raises(ValueError, match='initial'):
        evaluate_pair(result(True), b, [.48, .40], .02)


def test_whole_track_and_settling_window_are_checked():
    a, b = result(True), result(False)
    for key in ('partial', 'contacts_truncated', 'samples_truncated', 'contact_geometry_incomplete'):
        with pytest.raises(ValueError):
            evaluate_pair(dict(a, **{key: True}), b, [.48, .40], .02)
    for field, value in [('physics_steps', 12), ('simulation_time_s', float('nan'))]:
        altered = copy.deepcopy(a)
        altered['samples'][1][field] = value
        with pytest.raises(ValueError):
            evaluate_pair(altered, b, [.48, .40], .02)
    a['samples'][33]['bounds']['box']['min'][0] = -.232
    assert not evaluate_pair(a, b, [.48, .40], .02)['passed']
    b['samples'][189]['positions'][ACTOR][1] += .01
    assert not evaluate_pair(result(True), b, [.48, .40], .02)['passed']


def test_prepared_body_must_match_pinned_input_and_fit():
    from simscene.recipes.worktop_fit import worktop_fit
    row = worktop_fit(.48, .40, .02)['matches'][0]
    manifest = dict(source_ref=row['source_ref'], parameters=row['prepared_parameters'],
                    source_sha256=row['source_model_sha256'], profile_id='rigid_prop_v1')
    assert select_body(manifest, [.48, .40], .02)['source_ref'] == row['source_ref']
    for wrong in (dict(manifest, source_sha256='b'*64), dict(manifest, parameters={}),
                  dict(manifest, profile_id='visual_prop_v1')):
        with pytest.raises(ValueError):
            select_body(wrong, [.48, .40], .02)
    with pytest.raises(ValueError):
        select_body(manifest, [.05, .05], .02)


def test_pair_rejects_changed_worker_or_floor(tmp_path):
    from simscene.recipes.worktop_transfer import check_matched
    import json
    roots = [tmp_path/'a', tmp_path/'b']
    for i, root in enumerate(roots):
        root.mkdir()
        scene = {'scene_id': str(i), 'objects': {'table': {'collision': not i},
                                                 'floor': {'collision': True}, 'box': {'path': str(root/'model')}}}
        lock = dict(run_id=str(i), seed=42, runtime_version='fixture', physics_dt_s=1/60, physics_device='cpu',
                    worker_code_sha256={}, runtime_python_sha256='b'*64, requested_physics_steps=240,
                    asset_lock_sha256='a'*64)
        (root/'spec.json').write_text(json.dumps(scene))
        (root/'run-lock.json').write_text(json.dumps(lock))
    check_matched(*roots)
    (root/'run-lock.json').write_text(json.dumps(dict(lock, worker_code_sha256={'extra': 'changed'})))
    with pytest.raises(ValueError):
        check_matched(*roots)
    (root/'run-lock.json').write_text(json.dumps(lock))
    scene['objects']['floor']['collision'] = False
    (root/'spec.json').write_text(json.dumps(scene))
    with pytest.raises(ValueError):
        check_matched(*roots)


def test_portable_selections_cover_the_observed_pairs():
    import json
    from pathlib import Path
    from simscene.catalog.models import AssetRecord
    from simscene.recipes.io import portable

    root = Path(__file__).resolve().parents[1]
    report = json.loads((root/'docs/validation/tabletop-experiments.json').read_text())
    pairs = {r['source_sha256']: r for r in report['physics']['worktop_pairs']}
    for name in ('assets', 'crunch', 'notebook'):
        lock = json.loads((root/'examples/first_delivery'/(name + '.lock.json')).read_text())
        selection = portable(lock['assets']['box'])
        assert AssetRecord.from_dict(selection['source_record']).ref.to_dict() == selection['source_ref']
        row = select_body(selection, [.48, .4], .02)
        pair = pairs.pop(row['source_model_sha256'])
        assert pair['passed'] and pair['positive']['min_xy_margin_m'] >= .02
        assert pair['control']['contact_counts']['table'] == 0
    assert not pairs
