"""Build a reviewed tabletop through the installed server's stdio interface."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pxr import Usd, UsdGeom, UsdShade, UsdUtils

HERE = Path(__file__).resolve().parent
SCENE = 'daily_tabletop'


def load(name):
    return json.loads((HERE / name).read_text(encoding='utf8'))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def check_brief(boxes, selection):
    """Read actual geometry back from USD, including pairs without an explicit rule."""
    from simscene.layout_relations import check_relations
    actual = {}
    gap = selection['layout']['clearance_m']
    for item in selection['items']:
        name = item['id']
        lo, hi = boxes[name]
        if any(abs(hi[i]-lo[i]-item['size_m'][i]) > 2e-6 for i in range(3)):
            raise ValueError('Unexpected dimensions for ' + name)
        for other in actual.values():
            if all(hi[i] + gap > other['min'][i] + 1e-6 and
                   other['max'][i] + gap > lo[i] + 1e-6 for i in range(2)):
                raise ValueError('Insufficient spacing for ' + name)
        actual[name] = dict(min=lo, max=hi)
    check_relations(selection['layout']['relations'], actual, gap)


def inspect_export(path, case):
    """Reopen the export and check the brief without consulting planner offsets."""
    stage = Usd.Stage.Open(str(path))
    if not stage or stage.GetCompositionErrors():
        raise ValueError('USD composition failed')
    _, _, missing = UsdUtils.ComputeAllDependencies(str(path))
    if missing:
        raise ValueError('Missing USD dependencies')
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    boxes = {}
    for name in ['board', *sum(case['rows'], [])]:
        prim = stage.GetPrimAtPath('/World/' + name)
        box = cache.ComputeWorldBound(prim).ComputeAlignedRange()
        if box.IsEmpty():
            raise ValueError('Missing geometry for ' + name)
        boxes[name] = (list(box.GetMin()), list(box.GetMax()))
        if name != 'board':
            textures = set()
            for part in Usd.PrimRange(prim):
                api = part.GetMetadata('apiSchemas')
                if api and any(token.lower().startswith(('physx', 'physics')) for token in api.GetAppliedItems()):
                    raise ValueError('Residual physics on visual copy: ' + str(part.GetPath()))
                attr = part.GetAttribute('inputs:file')
                if attr:
                    textures.add(Path(attr.Get().resolvedPath))
            if any(not p.is_file() or not p.resolve().is_relative_to(path.parent.resolve()) for p in textures):
                raise ValueError('Unresolved or nonlocal texture on ' + name)
            if sorted(hashlib.sha256(p.read_bytes()).hexdigest() for p in textures) != case['texture_sha256'].get(name, []):
                raise ValueError('Texture set changed on ' + name)
    pad = case['minimum_gap_m'] - 1e-6
    lo, hi = boxes['board']
    if abs(hi[2] - case['top_m']) > 1e-6:
        raise ValueError('Board height changed')
    for name, (bottom, top) in boxes.items():
        if name == 'board':
            continue
        if (abs(bottom[2] - hi[2]) > 1e-6 or top[0] + pad > case['right_strip_start_m']
                or any(bottom[i] < lo[i] + pad or top[i] > hi[i] - pad for i in (0, 1))):
            raise ValueError('Support or reserved strip check failed for ' + name)
    if 'selection' in case:
        check_brief(boxes, case['selection'])
        return boxes
    for axis, pairs in enumerate((case['rows'], zip(*case['rows']))):
        for a, b in pairs:
            left, right = boxes[a], boxes[b]
            k = 1 - axis
            if (right[0][axis] - left[1][axis] < pad or
                    abs(left[0][k] + left[1][k] - right[0][k] - right[1][k]) > 2e-6):
                raise ValueError('Spacing or alignment changed between ' + a + ' and ' + b)
    (left, right), (_, behind) = case['rows']
    x_limit, y_limit = case['maximum_gaps_m']
    if (boxes[right][0][0] - boxes[left][1][0] > x_limit + 1e-6
            or boxes[behind][0][1] - boxes[right][1][1] > y_limit + 1e-6):
        raise ValueError('Proximity check failed')
    return boxes


def write_preview(path, destination):
    """Keep the full export intact and compose a portable UsdPreviewSurface view."""
    stage = Usd.Stage.Open(str(path))
    visible, alternate, outputs = [], [], []
    for prim in stage.Traverse():
        if prim.IsA(UsdGeom.Mesh):
            mesh = UsdGeom.Imageable(prim)
            if mesh.ComputePurpose() not in ('default', 'render') or mesh.ComputeVisibility() == 'invisible':
                continue
            material, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
            shader = material.ComputeSurfaceSource()[0] if material else None
            if not shader or shader.GetIdAttr().Get() != 'UsdPreviewSurface':
                raise ValueError('Missing UsdPreviewSurface on ' + str(prim.GetPath()))
            visible.append(prim.GetPath())
        if prim.IsA(UsdShade.Shader) and prim.GetName().startswith('mtlx_'):
            alternate.append(prim.GetPath())
        if prim.IsA(UsdShade.Material) and prim.HasAttribute('outputs:mtlx:surface'):
            outputs.append(prim.GetPath())
    if not visible:
        raise ValueError('No visible meshes in tabletop export')
    view = Usd.Stage.CreateNew(str(destination))
    view.GetRootLayer().subLayerPaths = ['./' + path.name]
    view.SetDefaultPrim(view.GetPrimAtPath(stage.GetDefaultPrim().GetPath()))
    UsdGeom.SetStageUpAxis(view, UsdGeom.GetStageUpAxis(stage))
    UsdGeom.SetStageMetersPerUnit(view, UsdGeom.GetStageMetersPerUnit(stage))
    for prim_path in outputs:
        view.GetPrimAtPath(prim_path).GetAttribute('outputs:mtlx:surface').SetConnections([])
    for prim_path in alternate:
        view.GetPrimAtPath(prim_path).SetActive(False)
    view.GetRootLayer().Save()
    return {'visible_meshes': len(visible), 'excluded_mtlx_nodes': len(alternate)}


async def build(session, out, breakfast, brief=None):
    async def call(tool, **params):
        response = await session.call_tool(tool, params)
        if response.isError:
            raise RuntimeError(tool + ' failed: ' + response.content[0].text)
        return response.structuredContent or json.loads(response.content[0].text)

    lock, case, layout = load('assets.lock.json'), load('case.json'), load('layout.json')
    variant = layout.pop('breakfast')
    if breakfast:
        case.update(case['breakfast'])
        layout['keepout_bounds'] = variant['keepout_bounds']
    slots = dict(zip(('front_left', 'front_right', 'back_left', 'back_right'), sum(case['rows'], [])))
    for rule in layout['relations']:
        rule['a'], rule['b'] = slots[rule['a']], slots[rule['b']]
        if breakfast and rule['type'] == 'near':
            rule['max_gap_m'] = variant['max_gap_m']
    if brief is not None:
        selection = await call('catalog_plan_tabletop', **brief)
        save(out/'selection.json', selection)
        if selection['status'] != 'planned':
            raise ValueError('Tabletop selection failed: ' + selection['status'])
        layout = selection['layout']
        roles = {item['id']: dict(item['ref'], query=item['query']) for item in selection['items']}
        remaining = selection['budget_bytes']
        case['board']['size'][:2] = selection['board_xy_m']
        case.update(selection=selection, rows=[list(roles)], minimum_gap_m=layout['clearance_m'],
                    right_strip_start_m=selection['board_xy_m'][0]/2 - selection['right_strip_m'])
    else:
        roles = {}
        for name in slots.values():
            selected = lock if name in lock['roles'] else lock['breakfast']
            roles[name] = dict(selected['roles'][name], source_id=selected['source_id'], revision=selected['revision'])
        remaining = (lock['breakfast'] if breakfast else lock)['download_budget_bytes']
    if any(r['source_id'] == lock['source_id'] for r in roles.values()):
        index = await call('catalog_refresh', source_id=lock['source_id'])
        save(out/'index.json', index)
    objects = {'board': case['board']}
    receipts = {}
    for name, role in roles.items():
        source = role['source_id']
        page = await call('catalog_search', query=role['query'],
                          filters={'source_ids': [source], 'required_capabilities': ['reviewed_visual_prop']})
        matches = [hit for hit in page['items'] if hit['ref']['asset_id'] == role['asset_id']
                   and hit['ref']['revision'] == role['revision']]
        if len(matches) != 1:
            raise ValueError('Pinned selection missing for ' + name)
        hit, = matches
        plan = await call('asset_plan', asset_ref=hit['ref'], profile_id=lock['profile_id'],
                          parameters=lock['parameters'], budget_bytes=remaining)
        if not plan['ready_to_fetch']:
            raise ValueError(str(plan['blocking_reasons']))
        job = await call('asset_prepare', plan_id=plan['plan_id'], request_id='prepare-' + name)
        save(out/(name + '-job.json'), job)
        receipt = await call('job_status', job_id=job['job_id'], wait_seconds=180,
                             receipt_path=str(out/(name + '-wait.json')))
        final = await call('job_status', job_id=job['job_id'])
        if receipt['state'] != 'completed' or final['state'] != 'completed':
            raise RuntimeError(str(final))
        result = final['result']
        remaining -= result['actual_download_bytes']
        binding = {key: result[key] for key in ('manifest_path', 'manifest_sha256')}
        objects[name] = {'kind': 'asset', 'asset_path': result['root'], 'asset_binding': binding}
        receipts[name] = {'query': role['query'], 'ref': hit['ref'], 'job_id': job['job_id'],
                          'metadata_bytes': page['budgets']['request_metadata_bytes'],
                          'download_bytes': result['actual_download_bytes'], 'cache_hit': result['cache_hit'],
                          'source_manifest_hash': result['source_manifest_hash'],
                          'license': plan['license_decision']}
    await call('scene_open', scene_id=SCENE)
    await call('scene_apply', scene_id=SCENE, base_revision=0, request_id='setup',
               operations=[{'op': 'add', 'id': name, 'object': obj} for name, obj in objects.items()])
    plan = await call('scene_plan_layout', scene_id=SCENE, ids=list(receipts), **layout)
    save(out/'plan.json', plan)
    await call('scene_apply', scene_id=SCENE, base_revision=plan['base_revision'],
               operations=plan['operations'], request_id='layout')
    validation = await call('scene_validate', scene_id=SCENE)
    measured = await call('scene_measure', scene_id=SCENE, ids=list(receipts), include_overlap_candidates=True)
    if validation['issues'] or measured['potential_render_bounds_overlaps']:
        raise ValueError('Invalid scene or overlapping render bounds')
    save(out/'scene.json', await call('scene_get', scene_id=SCENE))
    path = out/'tabletop.usda'
    await call('scene_export', scene_id=SCENE, destination=str(path))
    boxes = inspect_export(path, case)
    preview = out/'tabletop-preview.usda'
    materials = write_preview(path, preview)
    if inspect_export(preview, case) != boxes:
        raise ValueError('Preview changed the exported layout')
    result = {'assets': receipts, 'bounds_m': boxes, 'relation_checks': plan['relation_checks'],
              'preview_materials': materials,
              'physics_tested': False, 'scope': case['scope'], 'usd_version': list(Usd.GetVersion())}
    save(out/'checks.json', result)
    print(f"Verified {len(receipts)} visual props and {len(plan['relation_checks'])} relations in {path}")


async def main(out, breakfast, brief=None):
    out.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, SIMSCENE_HOME=str(out/'state'), SIMSCENE_V2_CONFIG=str(out/'v2.json'),
               SIMSCENE_CATALOG_DIRECTORY=str(out/'index'), SIMSCENE_CACHE=str(out/'assets'))
    server = StdioServerParameters(command=sys.executable, args=['-m', 'simscene.cli', 'mcp'], env=env)
    async with stdio_client(server) as streams, ClientSession(*streams) as session:
        await session.initialize()
        await build(session, out, breakfast, brief)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='New directory for scene, assets and receipts')
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument('--breakfast', action='store_true', help='Use three Physicl props and the Daily pear')
    variant.add_argument('--brief', help='Select reviewed props with a bounded English or Chinese brief')
    parser.add_argument('--xy', nargs=2, type=float, help='Board width and depth in metres for --brief')
    parser.add_argument('--budget-bytes', type=int, help='Selected-package budget for --brief')
    args = parser.parse_args()
    if args.brief is None and (args.xy or args.budget_bytes is not None):
        parser.error('--xy and --budget-bytes require --brief')
    params = None if args.brief is None else {'brief': args.brief}
    if args.xy:
        params.update(width_m=args.xy[0], depth_m=args.xy[1])
    if args.budget_bytes is not None:
        params.update(budget_bytes=args.budget_bytes)
    asyncio.run(main(args.output.expanduser().resolve(), args.breakfast, params))
