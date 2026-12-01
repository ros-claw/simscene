"""Offline NeoWorld projection, selected asset and admission regressions."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from simscene.acquisition.dispatch import acquire_selected
from simscene.acquisition.plans import make_plan
from simscene.acquisition.transfer import BudgetExceeded, TransferBudget, transfer_scope
from simscene.catalog.models import SearchRequest
from simscene.catalog.network import MetadataDeadline, MetadataError
from simscene.catalog.providers.base import Provider, ProviderPage
from simscene.catalog.providers.neoworld import (
    ATTRIBUTION_FILES, MANIFEST_SHA256, NeoWorldProvider, SOURCE_ID, REVISION, summarize_sidecars,
)
from simscene.catalog.registry import load_registry
from simscene.catalog.search import CursorInvalid, search_assets
from simscene.catalog.store import CatalogStore
from test_catalog_artvip import config_fixture, runtime_fixture

OBJECT_ID = 'hh_pedal_waste_bin-28dba1fa18--00001'
DRAWER_ID = 'fur_drawer_storage_unit-c7fa4c7f84--00005'
ROOT = f'objects/{OBJECT_ID}'
USDZ = f'{ROOT}/object.usdz'
SIDE_CARS = {
    f'{ROOT}/articulation.json': {
        'format': 'neoworld_object_dataset', 'version': 2, 'object_id': OBJECT_ID,
        'authority': 'motion_hypothesis', 'quality_verdict': 'NOT_EVALUATED',
        'coordinates': {'units': 'm', 'up_axis': '+z', 'metric_scale': 'unverified_from_images'},
        'bbox_object': {'dimensions': [.2, .2, .4]}, 'root_link': 'body',
        'links': [{'name': 'body'}, {'name': 'pedal'}, {'name': 'lid'}],
        'joints': [{'name': 'press', 'joint_type': 'revolute', 'parent': 'body', 'child': 'pedal',
                    'urdf': {'mimic': None}},
                   {'name': 'open', 'joint_type': 'revolute', 'parent': 'body', 'child': 'lid',
                    'urdf': {'mimic': {'joint': 'press', 'multiplier': 2., 'offset': 0.}}}],
    },
    f'{ROOT}/physics.json': {'schema_version': 1, 'object_id': OBJECT_ID, 'authority': 'estimated_not_measured',
                             'frame': 'canonical_urdf_link_local_z_up',
                             'joints': {'press': {'mimic': None},
                                        'open': {'mimic': {'joint': 'press', 'multiplier': 2., 'offset': 0.}}}},
}


def encoded(value):
    return json.dumps(value, sort_keys=True).encode()


def row():
    return {'object_id': OBJECT_ID, 'category': 'hh_pedal_waste_bin', 'category_name': 'Pedal waste bin',
            'domain': 'Household', 'family': 'Waste', 'subfamily': 'Bins', 'part_count': 3, 'joint_count': 3,
            'material_categories': ['metal'], 'parts': [{'large': 'x' * 9000}],
            'files': {'usd': USDZ, 'mesh': ROOT + '/object.glb', 'urdf': ROOT + '/object.urdf',
                      'annotations': ROOT + '/articulation.json', 'physics': ROOT + '/physics.json'}}


def drawer_row(asset_id=DRAWER_ID):
    base = row()
    folder = f'objects/{asset_id}'
    return dict(base, object_id=asset_id, category='fur_drawer_storage_unit', category_name='Drawer storage unit',
                subfamily='Drawers', material_categories=['wood'],
                files={key: path.replace(ROOT, folder) for key, path in base['files'].items()})


def mock_selected(sidecars=SIDE_CARS, model_path=USDZ):
    payloads = {name: encoded(values) for name, values in sidecars.items()}
    payloads[model_path] = b'fake bytes: USDZ framing validated by preparation'
    entries = []
    for name, content in payloads.items():
        pin = hashlib.sha256(content).hexdigest()
        entry = dict(path=name, type='file', size=len(content),
                     oid=hashlib.sha1(f'blob {len(content)}\0'.encode() + content).hexdigest())
        if name == model_path:
            entry['lfs'] = dict(size=len(content), oid=pin)
        entries.append(entry)

    def fetch(url, *, ledger=None, **_):
        if '/tree/' in url:
            content = encoded(entries)
        else:
            content = payloads[url.split(f'/resolve/{REVISION}/', 1)[1]]
        if ledger is not None:
            ledger.append({'category': 'metadata', 'bytes': len(content)})
        return content

    return payloads, fetch


class SelectedResponse(BytesIO):
    status = 200

    def __init__(self, content):
        super().__init__(content)
        self.headers = {'Content-Length': str(len(content))}


class NeoWorldTests(unittest.TestCase):
    def test_other_source_bytes_do_not_consume_neoworld_probe_budget(self):
        registry = load_registry()
        neo_search, sibling_transfer = Event(), Event()

        class Sibling(Provider):
            snapshot = 'sibling-index'

            def search(self, request):
                if not neo_search.wait(2):
                    raise AssertionError('NeoWorld did not reach the warm index')
                self.ledger.append({'category': 'metadata', 'bytes': 5000, 'embedded_preview_bytes': 64})
                sibling_transfer.set()
                return ProviderPage((), self.snapshot)

        with tempfile.TemporaryDirectory() as directory:
            store = CatalogStore(directory)
            provider = NeoWorldProvider(store, registry.get(SOURCE_ID), max_index_bytes=4096)
            asset_id = 'fur_drawer_storage_unit-c7fa4c7f84--00006'
            meta = drawer_row(asset_id)
            record = provider._record(meta)
            store.replace_index(SOURCE_ID, [record], provider.index_marker)
            articulation = dict(SIDE_CARS[ROOT+'/articulation.json'], object_id=asset_id,
                                joints=[dict(SIDE_CARS[ROOT+'/articulation.json']['joints'][0], joint_type='prismatic')])
            physics = dict(SIDE_CARS[ROOT+'/physics.json'], object_id=asset_id, joints={'press': {'mimic': None}})
            _, transport = mock_selected({meta['files']['annotations']: articulation,
                                          meta['files']['physics']: physics}, meta['files']['usd'])
            actual_search = store.search

            def interleaved_search(*args, **kwargs):
                neo_search.set()
                self.assertTrue(sibling_transfer.wait(2))
                return actual_search(*args, **kwargs)

            provider_bytes = []

            def fetch(url, **kwargs):
                payload = transport(url, **kwargs)
                provider_bytes.append(len(payload))
                return payload

            providers = {SOURCE_ID: provider, 'abo-glb': Sibling()}
            request = SearchRequest('drawer', source_ids=tuple(providers),
                                    required_capabilities=('declared_translational_joint',), limit=1)
            with patch.object(store, 'search', side_effect=interleaved_search), \
                 patch('simscene.catalog.providers.neoworld.fetch_metadata', side_effect=fetch):
                result = search_assets(request, registry=registry, providers=providers, index_directory=directory)
            self.assertEqual([row['ref']['asset_id'] for row in result.items], [asset_id])
            self.assertEqual(len(provider_bytes), 3)
            self.assertEqual(result.budgets['request_metadata_bytes'], sum(provider_bytes)+5000-64)
            self.assertEqual(result.budgets['request_preview_bytes'], 64)
            self.assertEqual(result.budgets['model_bytes'], 0)

    def test_pending_neoworld_probe_bytes_are_counted_at_outer_deadline(self):
        registry = load_registry()
        started, release, finished = Event(), Event(), Event()
        with tempfile.TemporaryDirectory() as directory:
            store = CatalogStore(directory)
            provider = NeoWorldProvider(store, registry.get(SOURCE_ID))
            record = provider._record(drawer_row('fur_drawer_storage_unit-c7fa4c7f84--00006'))
            store.replace_index(SOURCE_ID, [record], provider.index_marker)

            def blocked_read(url, *, ledger, **kwargs):
                ledger.append({'category': 'metadata', 'bytes': 73, 'status': 'pending'})
                started.set()
                release.wait(2)
                finished.set()
                raise MetadataDeadline('fixture transfer exceeds outer deadline')

            request = SearchRequest('drawer', source_ids=(SOURCE_ID,), deadline_seconds=.5,
                                    required_capabilities=('declared_translational_joint',), limit=1)
            with patch('simscene.catalog.providers.neoworld.fetch_metadata', side_effect=blocked_read):
                try:
                    result = search_assets(request, registry=registry, providers={SOURCE_ID: provider},
                                           index_directory=directory)
                    self.assertTrue(started.is_set())
                    self.assertEqual(result.source_statuses[SOURCE_ID]['status'], 'timeout')
                    self.assertEqual(result.budgets['request_metadata_bytes'], 73)
                    self.assertEqual(result.budgets['model_bytes'], 0)
                finally:
                    release.set()
                    self.assertTrue(finished.wait(2))

    def test_warm_interaction_search_reports_scoped_drawer_evidence_and_checks_budgets(self):
        registry = load_registry()
        with tempfile.TemporaryDirectory() as directory:
            store = CatalogStore(directory)
            provider = NeoWorldProvider(store, registry.get(SOURCE_ID))
            unseen = drawer_row('fur_drawer_storage_unit-c7fa4c7f84--00006')
            store.replace_index(SOURCE_ID, [provider._record(item) for item in [drawer_row(), unseen]],
                                provider.index_marker)
            options = {'registry': registry, 'providers': {SOURCE_ID: provider}, 'index_directory': directory}
            filters = {'source_ids': (SOURCE_ID,), 'required_capabilities': ('declared_translational_joint',), 'limit': 1}
            with patch('simscene.catalog.providers.hf_manifest.fetch_metadata') as manifest_fetch, \
                 patch('simscene.catalog.providers.neoworld.fetch_metadata') as sidecar_fetch:
                result = search_assets(SearchRequest('能滑动的抽屉', usage_policy='commercial', **filters), **options)
                self.assertEqual(len(result.items), 1)
                item = result.items[0]
                self.assertEqual(item['ref']['asset_id'], DRAWER_ID)
                self.assertEqual(item['interaction']['declared_joint_types'], ['prismatic'])
                self.assertEqual(item['interaction']['joint_evidence'], 'declared')
                self.assertEqual(item['interaction']['articulated_profile']['status'], 'runtime_verified')
                self.assertEqual(item['interaction']['articulated_profile']['profile_id'], 'articulated_prop_v1')
                self.assertEqual(item['interaction']['payload_fit'], 'requires_measured_fit')
                self.assertEqual(item['acquisition']['estimated_download_bytes'], 23821971)
                self.assertEqual(result.budgets['metadata_bytes'], 0)
                self.assertEqual(result.budgets['model_bytes'], 0)
                self.assertEqual(result.budgets['preview_bytes'], 0)
                manifest_fetch.assert_not_called()
                sidecar_fetch.assert_not_called()

            with patch('simscene.catalog.providers.neoworld.fetch_metadata', side_effect=MetadataError('fixture offline')):
                too_large = search_assets(SearchRequest('drawer', max_acquire_bytes=1, **filters), **options)
                no_measurement = search_assets(SearchRequest('drawer', size_range_m=(None, 1), **filters), **options)
            self.assertFalse(too_large.items)
            self.assertFalse(no_measurement.items)

    def test_only_three_unreviewed_candidates_receive_metadata_probes(self):
        registry = load_registry()
        with tempfile.TemporaryDirectory() as directory:
            store = CatalogStore(directory)
            provider = NeoWorldProvider(store, registry.get(SOURCE_ID))
            records, transports = [], []
            for index in range(6, 10):
                asset_id = f'fur_drawer_storage_unit-c7fa4c7f84--{index:05}'
                meta = drawer_row(asset_id)
                records.append(provider._record(meta))
                articulation = dict(SIDE_CARS[ROOT+'/articulation.json'], object_id=asset_id,
                                    joints=[dict(SIDE_CARS[ROOT+'/articulation.json']['joints'][0], joint_type='prismatic')])
                if index == 6:
                    articulation['source'] = {'license': 'CC-BY-NC-4.0'}
                physics = dict(SIDE_CARS[ROOT+'/physics.json'], object_id=asset_id, joints={'press': {'mimic': None}})
                _, transport = mock_selected({meta['files']['annotations']: articulation,
                                              meta['files']['physics']: physics}, meta['files']['usd'])
                transports.append((asset_id, transport))
            store.replace_index(SOURCE_ID, records, provider.index_marker)

            def fetch(url, **kwargs):
                self.assertTrue(url.endswith(('/articulation.json', '/physics.json')) or '/tree/' in url)
                _, transport = next(row for row in transports if row[0] in url)
                return transport(url, **kwargs)

            options = {'registry': registry, 'providers': {SOURCE_ID: provider}, 'index_directory': directory}
            request = SearchRequest('drawer', source_ids=(SOURCE_ID,), usage_policy='commercial',
                                    required_capabilities=('declared_translational_joint',), limit=8)
            with patch('simscene.catalog.providers.neoworld.fetch_metadata', side_effect=fetch) as http:
                result = search_assets(request, **options)
            self.assertEqual(http.call_count, 9)
            self.assertEqual(len(result.items), 2)
            self.assertTrue(all(item['interaction']['articulated_profile']['status']=='unverified' for item in result.items))
            self.assertNotIn(records[0].ref.asset_id, {item['ref']['asset_id'] for item in result.items})
            self.assertNotIn(records[3].ref.asset_id, {item['ref']['asset_id'] for item in result.items})
            self.assertGreater(result.budgets['metadata_bytes'], 0)
            self.assertEqual(result.budgets['model_bytes'], 0)
            self.assertFalse(store.get(records[1].ref).capabilities)

    def test_interaction_pagination_uses_frozen_rows_and_projection_generation(self):
        registry = load_registry()
        with tempfile.TemporaryDirectory() as directory:
            store = CatalogStore(directory)
            provider = NeoWorldProvider(store, registry.get(SOURCE_ID))
            scissors = drawer_row('oe_paper_scissors-7170b13eff--00002')
            scissors['category_name'] = 'Paper scissors'
            microwave = drawer_row('kit_microwave_oven-c6ad157260--00002')
            microwave['category_name'] = 'Microwave oven'
            store.replace_index(SOURCE_ID, [provider._record(item) for item in [scissors, microwave]],
                                provider.index_marker)
            options = {'registry': registry, 'providers': {SOURCE_ID: provider}, 'index_directory': directory}
            filters = {'source_ids': (SOURCE_ID,), 'required_capabilities': ('declared_rotational_joint',), 'limit': 1}
            with patch('simscene.catalog.providers.neoworld.fetch_metadata') as http:
                first = search_assets(SearchRequest('microwave scissors', **filters), **options)
                self.assertIsNotNone(first.next_cursor)
                continuation = SearchRequest('microwave scissors', cursor=first.next_cursor, **filters)
                second = search_assets(continuation, **options)
                self.assertNotEqual(first.items[0]['ref'], second.items[0]['ref'])
                self.assertEqual(second.budgets['request_metadata_bytes'], 0)
                http.assert_not_called()
                provider.shortlist_marker += ':next_projection'
                with self.assertRaises(CursorInvalid):
                    search_assets(continuation, **options)

    def test_manifest_refresh_is_content_pinned_and_cold_search_remains_compact(self):
        source = load_registry().get(SOURCE_ID)
        self.assertEqual(source.metadata_entries[0].revision, REVISION)
        self.assertFalse(source.default_enabled)
        self.assertEqual(len(MANIFEST_SHA256), 64)
        payload = encoded(row()) + b'\n'
        with tempfile.TemporaryDirectory() as directory:
            provider = NeoWorldProvider(CatalogStore(directory), source)
            with patch.object(provider, 'manifest_sha256', hashlib.sha256(payload).hexdigest()), \
                 patch('simscene.catalog.providers.hf_manifest.fetch_metadata', return_value=payload) as http:
                page = provider.search(SearchRequest('pedal'))
                self.assertEqual(len(page.items), 1)
                record = page.items[0]
                self.assertEqual(record.entry_path, USDZ)
                self.assertEqual(record.physics['joint_count']['value'], 3)
                self.assertFalse(record.capabilities)
                self.assertLess(len(encoded(record.to_dict())), 3500)
                provider.search(SearchRequest('pedal'))
                self.assertEqual(http.call_count, 1)
                marker = provider.snapshot
                http.return_value = payload + b' '
                with self.assertRaises(MetadataError):
                    provider.refresh()
                self.assertEqual(provider.snapshot, marker)

    def test_mimic_is_a_selected_declared_fact_and_blocks_only_articulated_route(self):
        source = load_registry().get(SOURCE_ID)
        with tempfile.TemporaryDirectory() as directory:
            config = config_fixture(directory)
            store = CatalogStore(config['index_directory'])
            provider = NeoWorldProvider(store, source)
            record = provider._record(row())
            store.replace_index(SOURCE_ID, [record], provider.index_marker)
            _, fetch = mock_selected()
            with patch('simscene.catalog.providers.neoworld.fetch_metadata', side_effect=fetch):
                selected = provider.resolve(record.ref)
            compact = selected.provenance['selected_articulation']
            self.assertEqual(compact['movable_joint_count'], 2)
            self.assertEqual(compact['mimic'][0]['driver'], 'press')
            self.assertEqual(compact['physics_authority'], 'estimated_not_measured')
            self.assertEqual(compact['metric_scale'], 'unverified_from_images')
            self.assertEqual(selected.availability['acquisition']['path'], USDZ)
            runtime = runtime_fixture()
            articulated = make_plan(record.ref, 'articulated_prop_v2',
                {'source_physics_policy': 'preserve_valid', 'proxy_tolerance_m': .002},
                record=selected, runtime=runtime, config=config)
            self.assertFalse(articulated['ready_to_fetch'])
            self.assertTrue(any('mimic' in why['detail'] for why in articulated['blocking_reasons']))
            visual = make_plan(record.ref, 'visual_prop_v1',
                {'source_physics_policy': 'replace_visual_only', 'proxy_tolerance_m': .002},
                record=selected, runtime=runtime, config=config)
            self.assertTrue(visual['ready_to_fetch'])
            self.assertEqual(summarize_sidecars(*SIDE_CARS.values(), OBJECT_ID), compact)

    def test_acquisition_downloads_only_pinned_files_then_copies_warm_source(self):
        source = load_registry().get(SOURCE_ID)
        with tempfile.TemporaryDirectory() as directory:
            config = config_fixture(directory)
            store = CatalogStore(config['index_directory'])
            provider = NeoWorldProvider(store, source)
            record = provider._record(row())
            store.replace_index(SOURCE_ID, [record], provider.index_marker)
            payloads, fetch = mock_selected()
            notices = {'LICENSE': b'fixture license', 'README.md': b'fixture attribution'}
            payloads.update(notices)
            pins = {path: (len(content), hashlib.sha256(content).hexdigest())
                    for path, content in notices.items()}

            def open_selected(request, timeout):
                path = request.full_url.split(f'/resolve/{REVISION}/', 1)[1]
                return SelectedResponse(payloads[path])

            with patch.dict(ATTRIBUTION_FILES, pins), \
                 patch('simscene.catalog.providers.neoworld.fetch_metadata', side_effect=fetch), \
                 patch('simscene.acquisition.transfer.build_opener') as client:
                client.return_value.open.side_effect = open_selected
                selected = provider.resolve(record.ref)
                params = {'source_physics_policy': 'replace_visual_only', 'proxy_tolerance_m': .002}
                runtime = runtime_fixture()
                normal = make_plan(record.ref, 'visual_prop_v1', params, record=selected,
                                   runtime=runtime, config=config)
                with transfer_scope(TransferBudget(1, 100_000, 100_000)):
                    with self.assertRaisesRegex(BudgetExceeded, 'download budget') as blocked:
                        acquire_selected(normal, config=config)
                self.assertEqual(blocked.exception.actual_download_bytes, 0)
                client.return_value.open.assert_not_called()

                cold = acquire_selected(normal, config=config, job_directory=Path(directory)/'cold')
                self.assertEqual(client.return_value.open.call_count, 5)
                self.assertTrue(client.return_value.open.call_args.args[0].full_url.endswith('/object.usdz'))
                self.assertEqual(cold['actual_download_bytes'], sum(map(len, payloads.values())))
                self.assertEqual(Path(cold['root']).read_bytes(), payloads[USDZ])
                self.assertEqual({entry['path'] for entry in cold['files']}, set(payloads))
                self.assertEqual(cold['neoworld_articulation']['mimic'][0]['driver'], 'press')

                warm = acquire_selected(normal, config=config, job_directory=Path(directory)/'warm')
                self.assertEqual(client.return_value.open.call_count, 5)
                self.assertEqual(warm['actual_download_bytes'], 0)
                self.assertEqual(warm['manifest_sha256'], cold['manifest_sha256'])
                self.assertEqual(warm['job_copy_bytes'], cold['job_copy_bytes'])
                self.assertEqual(Path(warm['root']).read_bytes(), payloads[USDZ])

    def test_unsafe_manifest_cannot_redirect_selected_object(self):
        source = load_registry().get(SOURCE_ID)
        with tempfile.TemporaryDirectory() as directory:
            provider = NeoWorldProvider(CatalogStore(directory), source)
            changed = row()
            changed['files']['usd'] = 'objects/other/object.usdz'
            with self.assertRaisesRegex(ValueError, 'path'):
                provider._record(changed)
