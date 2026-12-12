"""Offline contracts for the explicitly selected USDCraft Daily distribution."""
import subprocess
from types import SimpleNamespace

import pytest

from simscene.acquisition.plans import make_plan
from simscene.catalog import SearchRequest, load_registry, validate_source
from simscene.catalog.config import read
from simscene.catalog.providers.factory import make_provider
from simscene.catalog.search import search_assets
from simscene.catalog.store import CatalogStore

SOURCE = 'usdcraft-daily'
PARAMS = {'source_physics_policy': 'replace_visual_only', 'proxy_tolerance_m': .001}


def fixture_row():
    return dict(object_id='ds2_V0499_01', category_id='V0499', category='Peach', category_zh='桃子',
                path='deformable/F05_soft_food/V0499_peach/01_a_ripe_peach_with_a_fuzzy_yellow_orange_skin_mea',
                family='F05', title='Yellow peach', mechanisms='RIGID', part_count='1', joint_count='0',
                surface_deformable='0', volume_deformable='0', rigid='1', rod='false',
                physx_sha256='fb9b4b416719562d7fe9d8cacc98b676cb6ecc0c7f0b2d7889d54948dced321d')


@pytest.fixture
def provider(tmp_path):
    return make_provider(CatalogStore(tmp_path), load_registry().get(SOURCE), read())


def test_daily_requires_exact_manifest_and_no_implicit_admission(provider):
    source = provider.source.to_dict()
    assert not source['default_enabled'] and source['state'] == 'audited'
    for key, value in [('source_id', 'alias'), ('repository', 'other/daily')]:
        with pytest.raises(ValueError):
            validate_source(dict(source, **{key: value}))
    source['metadata_entries'][0]['revision'] = 'f' * 40
    with pytest.raises(ValueError):
        validate_source(source)
    with pytest.raises(ValueError, match='manifest'):
        list(provider.rows(b'bad header\n'))


def test_warm_chinese_query_returns_only_visual_pins_and_inspected_size(provider, tmp_path):
    peach = provider._record(fixture_row())
    other = provider._record(dict(fixture_row(), object_id='ds2_V0499_02',
                                  path='deformable/F05_soft_food/V0499_peach/02_another',
                                  rigid='0', mechanisms='SURFACE', surface_deformable='1'))
    provider.store.replace_index(SOURCE, (peach, other), provider.index_marker)
    page = search_assets(SearchRequest('桃子', source_ids=[SOURCE], size_range_m=(.06, .08),
                                       required_capabilities=['reviewed_visual_prop']), index_directory=tmp_path)
    assert [item['ref'] for item in page.items] == [peach.ref.to_dict()]
    assert page.items[0]['acquisition']['estimated_download_bytes'] == 2052670
    assert page.budgets['metadata_bytes'] == page.budgets['model_bytes'] == 0
    assert other.has_capability('declared_surface_deformable')
    assert 'acquisition' not in other.availability and other.dimensions_m is None
    assert not peach.has_capability('rigid_body')
    assert provider.resolve(peach.ref) == peach
    provider.store.replace_index(SOURCE, (peach,), 'obsolete')
    with pytest.raises(ValueError, match='stale'):
        provider.resolve(peach.ref)


@pytest.mark.parametrize('change', [{'path': '../model'}, {'joint_count': '-1'}, {'rod': 'true'},
                                    {'mechanisms': 'SURFACE'}, {'physx_sha256': 'c'*64},
                                    {'object_id': 'ds2_V0499_02'}])
def test_reject_inconsistent_daily_metadata(provider, change):
    with pytest.raises(ValueError):
        provider._record(dict(fixture_row(), **change))


def test_daily_visual_plan_checks_exact_member_pins_and_uses_host_usd(provider, tmp_path):
    pytest.importorskip('pxr.Usd')
    record = provider._record(fixture_row())
    config = dict(read(), home=str(tmp_path), runtime_manifest=str(tmp_path/'missing-sdk.json'))
    def plan(**kwargs):
        return make_plan(record.ref, parameters=PARAMS, record=record, config=config, **kwargs)
    good = plan()
    assert good['ready_to_fetch'] and good['target']['engine'] == 'openusd'
    assert good['acquisition']['files_complete']
    assert not plan(budgets={'download_bytes': 2000000})['ready_to_fetch']
    assert not plan(profile_id='static_fixture_v1')['ready_to_fetch']
    record.availability['acquisition']['files'][0]['sha256'] = '0'*64
    assert not plan()['ready_to_fetch']
    assert provider._record(fixture_row()).availability['acquisition'] == good['acquisition']


def test_doctor_distinguishes_gpu_library_mismatch_and_exhausted_shared_memory(monkeypatch):
    from simscene import environment
    monkeypatch.setattr(environment.shutil, 'which', lambda _: '/bin/nvidia-smi')
    monkeypatch.setattr(environment.shutil, 'disk_usage', lambda _: SimpleNamespace(free=0))
    def mismatch(*args, **kwargs):
        raise subprocess.CalledProcessError(18, args[0], output='Failed to initialize NVML: Driver/library version mismatch')
    monkeypatch.setattr(environment.subprocess, 'run', mismatch)
    report = environment.probe()
    assert report['gpu']['reason'] == 'driver_library_mismatch'
    assert report['shared_memory']['free_bytes'] == 0
    assert report['shared_memory']['status'] == 'full'


def test_visual_copy_strips_physx_even_without_the_schema_plugin():
    Usd = pytest.importorskip('pxr.Usd')
    from pxr import Sdf
    from simscene.preparation.usd_layers import _strip_physics
    stage = Usd.Stage.CreateInMemory()
    prim = stage.DefinePrim('/Model', 'Mesh')
    prim.SetMetadata('apiSchemas', Sdf.TokenListOp.CreateExplicit(
        ['MaterialBindingAPI', 'PhysxConvexDecompositionCollisionAPI', 'PhysicsCollisionAPI']))
    _strip_physics(stage)
    assert prim.GetMetadata('apiSchemas').GetAppliedItems() == ['MaterialBindingAPI']


def test_physicl_search_packaged_selection_no_remote_calls(tmp_path, monkeypatch):
    from simscene.catalog.search import resolve_asset
    def no_network(*args, **kwargs):
        raise AssertionError('curated searches must stay local')
    monkeypatch.setattr('urllib.request.OpenerDirector.open', no_network)
    page = search_assets(SearchRequest('咖啡杯', source_ids=['physicl-simready'],
                                       required_capabilities=['reviewed_visual_prop']), index_directory=tmp_path)
    assert len(page.items) == 1 and page.budgets['metadata_bytes'] == 0
    record = resolve_asset(page.items[0]['ref'], index_directory=tmp_path)
    assert record.ref.asset_id == 'coffee_mug_0986239d'
    assert record.license['license'] == 'CC-BY-4.0' and 'Physicl' in record.license['attribution']
    assert record.dimensions_m == pytest.approx([.147, .093, .102])
    files = record.availability['acquisition']['files']
    assert sum(f['path'].endswith('NOTICE.txt') for f in files) == 2
    assert not any('.thumbs' in f['path'] for f in files)
    assert any(f['path'].endswith('root_usds.json') for f in files)
    assert not record.has_capability('rigid_body')
    pytest.importorskip('pxr.Usd')
    config = dict(read(), home=str(tmp_path), runtime_manifest=str(tmp_path/'no-isaac'))
    plan = make_plan(record.ref, record=record, parameters=PARAMS, config=config)
    assert plan['ready_to_fetch'] and plan['target']['engine'] == 'openusd'
    record.license.pop('attribution')
    assert not make_plan(record.ref, record=record, parameters=PARAMS, config=config)['ready_to_fetch']


def test_breakfast_bowl_is_a_cereal_bowl(tmp_path):
    for query in ('饭碗', '麦片碗', 'cereal bowl'):
        page = search_assets(SearchRequest(query, source_ids=['physicl-simready']), index_directory=tmp_path)
        assert [hit['ref']['asset_id'] for hit in page.items] == ['cereal_bowl_5fcfcc3e']
        assert page.items[0]['visual_preparation'] is True


def test_unselected_daily_has_actionable_block_without_runtime_probe(provider, tmp_path, monkeypatch):
    def unexpected():
        raise AssertionError('no OpenUSD installation needed for metadata-only answers')
    monkeypatch.setattr('simscene.preparation.environment.visual_runtime', unexpected)
    row = dict(fixture_row(), object_id='ds2_V0499_02',
               path='deformable/F05_soft_food/V0499_peach/02_another')
    record = provider._record(row)
    result = make_plan(record.ref, record=record, config=dict(read(), home=str(tmp_path)))
    assert not result['ready_to_fetch']
    assert [b['code'] for b in result['blocking_reasons']] == ['source_unavailable']
    assert 'reviewed_visual_prop' in result['blocking_reasons'][0]['detail']


def test_understated_visual_budget_is_rejected(provider, tmp_path):
    pytest.importorskip('pxr.Usd')
    record = provider._record(fixture_row())
    record.availability['estimated_download_bytes'] = 1
    plan = make_plan(record.ref, record=record, parameters=PARAMS, budgets={'download_bytes': 1},
                     config=dict(read(), home=str(tmp_path)))
    assert not plan['ready_to_fetch']
    assert 'verification_failed' in {b['code'] for b in plan['blocking_reasons']}


@pytest.mark.parametrize('fts', [True, False])
def test_reviewed_filter_precedes_candidate_limit(provider, fts):
    from dataclasses import replace
    if fts and not provider.store.fts:
        pytest.skip('SQLite lacks FTS5')
    provider.store.fts = fts
    peach = provider._record(fixture_row())
    others = [
        replace(peach, ref=replace(peach.ref, asset_id=f'ds2_V0001_{n:03d}'),
                capabilities={}, availability={'status': 'metadata_only'})
        for n in range(105)
    ]
    provider.store.replace_index(SOURCE, [*others, peach], provider.index_marker)
    query = SearchRequest('RIGID', source_ids=[SOURCE], required_capabilities=['reviewed_visual_prop'])
    assert [r.ref for r in provider.search(query).items] == [peach.ref]
    assert not provider.search(replace(query, query='nonexistent')).items
    assert len(provider.search(replace(query, required_capabilities=[])).items) == 100
