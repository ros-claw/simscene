"""Offline NeoWorld projection, selected asset and admission regressions."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from simscene.acquisition.dispatch import acquire_selected
from simscene.acquisition.plans import make_plan
from simscene.acquisition.transfer import BudgetExceeded, TransferBudget, transfer_scope
from simscene.catalog.models import SearchRequest
from simscene.catalog.network import MetadataError
from simscene.catalog.providers.neoworld import (
    ATTRIBUTION_FILES, MANIFEST_SHA256, NeoWorldProvider, SOURCE_ID, REVISION, summarize_sidecars,
)
from simscene.catalog.registry import load_registry
from simscene.catalog.store import CatalogStore
from test_catalog_artvip import config_fixture, runtime_fixture

OBJECT_ID = 'hh_pedal_waste_bin-28dba1fa18--00001'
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


def mock_selected():
    payloads = {name: encoded(values) for name, values in SIDE_CARS.items()}
    payloads[USDZ] = b'fake bytes: USDZ framing validated by preparation'
    entries = []
    for name, content in payloads.items():
        pin = hashlib.sha256(content).hexdigest()
        entry = dict(path=name, type='file', size=len(content),
                     oid=hashlib.sha1(f'blob {len(content)}\0'.encode() + content).hexdigest())
        if name == USDZ:
            entry['lfs'] = dict(size=len(content), oid=pin)
        entries.append(entry)

    def fetch(url, **_):
        if '/tree/' in url:
            return encoded(entries)
        return payloads[url.split(f'/resolve/{REVISION}/', 1)[1]]

    return payloads, fetch


class SelectedResponse(BytesIO):
    status = 200

    def __init__(self, content):
        super().__init__(content)
        self.headers = {'Content-Length': str(len(content))}


class NeoWorldTests(unittest.TestCase):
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
