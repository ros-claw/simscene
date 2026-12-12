"""Replay both briefs with the measured footprints, without network access."""
import json
from pathlib import Path

import pytest

from simscene.catalog.models import AssetRef
from simscene.catalog.providers import physicl, usdcraft_daily
from simscene.layout_relations import check_relations, solve

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'examples/daily_tabletop'


def load(name):
    return json.loads((EXAMPLE / name).read_text(encoding='utf8'))


@pytest.mark.parametrize('variant', ['daily', 'breakfast'])
def test_recorded_tabletop_replays_with_current_pins_and_constraints(variant):
    evidence = json.loads((ROOT / 'docs/validation/daily-tabletop-evidence.json').read_text())
    build = evidence['builds'][variant]
    case, lock, layout = load('case.json'), load('assets.lock.json'), load('layout.json')
    if variant == 'breakfast':
        case.update(case['breakfast'])
        layout['keepout_bounds'] = layout['breakfast']['keepout_bounds']
    names = sum(case['rows'], [])
    slots = dict(zip(('front_left', 'front_right', 'back_left', 'back_right'), names))
    for rule in layout['relations']:
        for key in ('a', 'b'):
            rule[key] = slots[rule[key]]
        if variant == 'breakfast' and rule['type'] == 'near':
            rule['max_gap_m'] = layout['breakfast']['max_gap_m']
    items, boxes = [], {}
    for name in names:
        receipt = build['assets'][name]
        selection = lock if name in lock['roles'] else lock['breakfast']
        role = selection['roles'][name]
        ref = AssetRef(selection['source_id'], role['asset_id'], selection['revision'])
        assert receipt['ref'] == ref.to_dict() and receipt['query'] == role['query']
        provider = usdcraft_daily if ref.source_id == 'usdcraft-daily' else physicl
        package, _ = provider.selected_package(ref)
        assert sum(f['size'] for f in package['files']) == receipt['download_bytes']
        assert sorted(f['sha256'] for f in package['files'] if f['path'].endswith('.png')) == (
            case['texture_sha256'].get(name, []))
        warm = evidence['warm_preparations'][ref.asset_id]
        assert warm['cache_hit'] and warm['actual_download_bytes'] == 0
        assert warm['source_manifest_hash'] == receipt['source_manifest_hash']
        lo, hi = build['bounds_m'][name]
        boxes[name] = {'min': lo, 'max': hi}
        items.append({'id': name, 'size_m': [b-a for a, b in zip(lo, hi)]})
    assert sum(r['download_bytes'] for r in build['assets'].values()) == build['total_selected_bytes']
    assert build['total_selected_bytes'] <= (lock if variant == 'daily' else lock['breakfast'])['download_budget_bytes']
    width, depth, _ = case['board']['size']
    request = dict(items=items, relations=layout['relations'], seed=layout['seed'], clearance_m=layout['clearance_m'],
                   support={'min_xy': [-width/2, -depth/2], 'max_xy': [width/2, depth/2]},
                   reserved_xy=[{'min_xy': k['min'][:2], 'max_xy': k['max'][:2]} for k in layout['keepout_bounds']])
    plan = solve(request)
    for row in plan['placements']:
        box = boxes[row['id']]
        center = [(box['min'][k]+box['max'][k])/2 for k in (0, 1)]
        assert row['offset_xy'] == pytest.approx(center, abs=1e-6)
    checks = check_relations(layout['relations'], boxes, layout['clearance_m'])
    assert len(checks) == len(build['relation_checks']) == 9
    assert all(c['satisfied'] for c in checks)
    assert evidence['physical_steps'] == 0


def test_preview_layer_retains_original_and_requires_a_bound_preview_surface(tmp_path):
    pytest.importorskip('pxr.Usd')
    from pxr import Sdf, Usd, UsdGeom, UsdShade
    from examples.daily_tabletop.build import write_preview
    path = tmp_path/'tabletop.usda'
    stage = Usd.Stage.CreateNew(str(path))
    stage.SetDefaultPrim(stage.DefinePrim('/World', 'Xform'))
    mesh = UsdGeom.Mesh.Define(stage, '/World/cup')
    mat = UsdShade.Material.Define(stage, '/World/M')
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(mat)
    for context, name, shader_id in [('', 'previewShader', 'UsdPreviewSurface'),
                                     ('mtlx', 'mtlx_OpenPBR', 'ND_open_pbr_surface_surfaceshader')]:
        shader = UsdShade.Shader.Define(stage, '/World/M/' + name)
        shader.CreateIdAttr(shader_id)
        output = shader.CreateOutput('surface', Sdf.ValueTypeNames.Token)
        mat.CreateSurfaceOutput(context).ConnectToSource(output)
    stage.GetRootLayer().Save()
    before = path.read_bytes()
    preview = tmp_path/'preview.usda'
    assert write_preview(path, preview) == {'visible_meshes': 1, 'excluded_mtlx_nodes': 1}
    copy = Usd.Stage.Open(str(preview))
    assert not copy.GetPrimAtPath('/World/M/mtlx_OpenPBR').IsActive()
    assert not UsdShade.Material.Get(copy, '/World/M').GetSurfaceOutput('mtlx').HasConnectedSource()
    assert path.read_bytes() == before and stage.GetPrimAtPath('/World/M/mtlx_OpenPBR').IsActive()
    mat.GetSurfaceOutput().DisconnectSource()
    stage.GetRootLayer().Save()
    with pytest.raises(ValueError, match='UsdPreviewSurface'):
        write_preview(path, tmp_path/'invalid.usda')


def test_reopened_brief_checks_sizes_spacing_and_relative_positions():
    pytest.importorskip('pxr.Usd')
    from examples.daily_tabletop.build import check_brief
    from simscene.catalog.tabletop import plan_tabletop
    from simscene.scene import SceneError

    selection = plan_tabletop('pear left of peach')
    boxes = {}
    for row in selection['items']:
        x = -.1 if row['id'] == 'pear' else .04
        w, d, h = row['size_m']
        boxes[row['id']] = ([x, 0., .74], [x+w, d, .74+h])
        assert (ROOT/row['preview']).is_file()
    check_brief(boxes, selection)
    boxes['pear'][1][2] += .02
    with pytest.raises(ValueError, match='dimensions'):
        check_brief(boxes, selection)
    boxes['pear'][1][2] -= .02
    for v in boxes['pear']:
        v[0] += .11
    with pytest.raises(ValueError, match='spacing'):
        check_brief(boxes, selection)
    for v in boxes['pear']:
        v[0] += .15
    with pytest.raises(SceneError, match='relation'):
        check_brief(boxes, selection)
