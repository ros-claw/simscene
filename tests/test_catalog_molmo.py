"""MolmoSpaces catalog selection and bounded mirror transport regressions."""
from email.message import Message
import hashlib
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from simscene.acquisition.dispatch import acquire_selected
from simscene.acquisition.plans import make_plan
from simscene.acquisition.transfer import TransferBudget
from simscene.assets import SearchError
from simscene.catalog.models import AssetRef, SearchRequest
from simscene.catalog.providers.molmo import MolmoProvider, REVISION, SOURCE_ID
from simscene.catalog.registry import load_registry
from simscene.catalog.store import CatalogStore
from test_catalog_artvip import config_fixture, runtime_fixture


class Response(BytesIO):
    def __init__(self, body, status=206, content_range=None):
        super().__init__(body)
        self.status = status
        self.headers = Message()
        self.headers['Content-Length'] = str(len(body))
        if content_range is not None:
            self.headers['Content-Range'] = content_range


class MolmoTests(unittest.TestCase):
    def test_catalog_distinguishes_single_and_grouped_archive_sizes(self):
        source = load_registry().get(SOURCE_ID)
        with tempfile.TemporaryDirectory() as directory:
            provider = MolmoProvider(CatalogStore(directory), source)
            self.assertEqual(provider.refresh()['records'], 8)
            selected = provider.resolve(AssetRef(SOURCE_ID, 'Mug_1', REVISION))
            self.assertEqual(selected.availability['granularity'], 'category_archive')
            self.assertEqual(selected.availability['acquisition']['archive']['size'], 279131)
            self.assertEqual(selected.license['license'], 'CC-BY-4.0')
            self.assertIsNone(selected.dimensions_m)
            self.assertFalse(selected.capabilities)
            page = provider.search(SearchRequest('side table'))
            self.assertEqual(page.bytes_read, 0)
            self.assertEqual(page.items[0].availability['granularity'], 'asset_package')
            with self.assertRaisesRegex(ValueError, 'curated'):
                provider.resolve(AssetRef(SOURCE_ID, 'Mug_2', REVISION))

    def test_range_response_is_checked_before_any_body_is_read(self):
        budget = TransferBudget(100, 100, 100)
        with patch('simscene.acquisition.transfer.build_opener') as opener:
            cases = [(200, None, {}), (206, 'bytes 11-13/100', {}), (206, None, {}),
                     (206, 'bytes 10-12/100', {'Content-Range': 'bytes 11-13/100'}),
                     (206, 'bytes 10-12/100', {'Content-Length': '200'})]
            for status, content_range, extra in cases:
                response = Response(b'bad', status, content_range)
                for field, value in extra.items():
                    response.headers[field] = value
                with patch.object(response, 'read', wraps=response.read) as read:
                    opener.return_value.open.return_value = response
                    with self.assertRaisesRegex(SearchError, 'range'):
                        budget.download('https://example.test/archive.tar', max_bytes=3,
                                        expected_content_range=(10, 12, 100))
                    read.assert_not_called()
            self.assertEqual(budget.actual_download_bytes, 0)

    @unittest.skipUnless(shutil.which('zstd'), 'Molmo acquisition uses the optional zstd executable')
    def test_exact_range_selects_only_frozen_root_and_warm_copy_is_offline(self):
        source = load_registry().get(SOURCE_ID)
        asset_id = 'Mug_1'
        root = f'{asset_id}/{asset_id}.usda'
        fixture = b'#usda 1.0\n'
        archive_bytes = BytesIO()
        with tarfile.open(fileobj=archive_bytes, mode='w') as tar:
            for path in (root, 'Mug_2/Mug_2.usda'):
                member = tarfile.TarInfo(path)
                member.size = len(fixture)
                tar.addfile(member, BytesIO(fixture))
        tar_bytes = archive_bytes.getvalue()
        zstd_bytes = subprocess.check_output(['zstd', '-cq'], input=tar_bytes)
        offset = 8192
        row = {'asset_id': asset_id, 'title': 'Mug 1', 'category': 'mug', 'tags': ['cup'],
               'archive': {'name': 'thor_Mug.tar.zst', 'offset': offset, 'size': len(zstd_bytes),
                           'inflated_size': len(tar_bytes), 'object_count': 2,
                           'sha256': hashlib.sha256(zstd_bytes).hexdigest()},
               'files': [{'path': root, 'size': len(fixture), 'sha256': hashlib.sha256(fixture).hexdigest()}]}
        with tempfile.TemporaryDirectory() as directory, \
             patch('simscene.catalog.providers.molmo.load_projection', return_value=[row]), \
             patch('simscene.acquisition.transfer.build_opener') as opener:
            from simscene.catalog.providers.molmo import SHARD_BYTES
            config = config_fixture(directory)
            store = CatalogStore(config['index_directory'])
            provider = MolmoProvider(store, source)
            ref = AssetRef(SOURCE_ID, asset_id, REVISION)
            selected = provider.resolve(ref)
            parameters = {'source_physics_policy': 'replace_visual_only', 'proxy_tolerance_m': .002}
            runtime = runtime_fixture()
            articulated = make_plan(ref, 'articulated_prop_v2', record=selected, config=config, runtime=runtime)
            self.assertFalse(articulated['ready_to_fetch'])
            plan = make_plan(ref, 'visual_prop_v1', parameters, record=selected, config=config, runtime=runtime)
            self.assertTrue(plan['ready_to_fetch'])
            for name, budget in (('unpacked_bytes', len(tar_bytes)-1), ('staging_bytes', 1)):
                blocked = make_plan(ref, 'visual_prop_v1', parameters, budgets={name: budget},
                                    record=selected, config=config, runtime=runtime)
                self.assertFalse(blocked['ready_to_fetch'])
                self.assertTrue(any(reason['code']=='budget_exceeded' for reason in blocked['blocking_reasons']))
            small_cache = make_plan(ref, 'visual_prop_v1', parameters, record=selected, runtime=runtime,
                                    config=dict(config, asset_cache_capacity_bytes=1))
            self.assertFalse(small_cache['ready_to_fetch'])
            warm_only = make_plan(ref, 'visual_prop_v1', parameters, record=selected, runtime=runtime,
                                  config=config, budgets={'staging_bytes': plan['estimated_source_cache_bytes']})
            self.assertTrue(warm_only['ready_to_fetch'])
            self.assertTrue(warm_only['warm_source_cache_required'])
            expected_range = f'bytes {offset}-{offset + len(zstd_bytes) - 1}/{SHARD_BYTES}'
            changed_payload = zstd_bytes[:-1] + bytes([zstd_bytes[-1] ^ 1])
            opener.return_value.open.return_value = Response(changed_payload, content_range=expected_range)
            with patch('simscene.acquisition.molmo._write_tar') as decompress:
                with self.assertRaisesRegex(SearchError, 'archive hash differs') as failure:
                    acquire_selected(plan, config=config)
                decompress.assert_not_called()
            self.assertEqual(failure.exception.actual_download_bytes, len(zstd_bytes))
            self.assertFalse(any(Path(config['asset_cache_directory']).glob('*/simscene-lock.json')))
            opener.return_value.open.reset_mock()

            opener.return_value.open.return_value = Response(zstd_bytes, content_range=expected_range)
            output = Path(directory)/'cold'
            acquired = acquire_selected(plan, config=config, job_directory=output)
            self.assertEqual(opener.return_value.open.call_args.args[0].get_header('Range'),
                             'bytes=' + expected_range.split()[1].split('/')[0])
            self.assertEqual(acquired['actual_download_bytes'], len(zstd_bytes))
            self.assertEqual(Path(acquired['root']).read_bytes(), fixture)
            self.assertEqual({f['path'] for f in acquired['files']}, {root, 'ATTRIBUTION.md'})
            self.assertIn('Allen Institute for AI', (output/'source'/'ATTRIBUTION.md').read_text())
            cache = Path(config['asset_cache_directory'])/acquired['package_sha256']
            cache_lock = cache/'simscene-lock.json'
            original_lock = cache_lock.read_bytes()
            changed_lock = json.loads(original_lock)
            modified = changed_lock['files'][0]
            (cache/'mutable.bin').write_bytes((cache/modified['path']).read_bytes())
            modified['path'] = 'mutable.bin'
            cache_lock.write_text(json.dumps(changed_lock))
            with patch('simscene.cache._sha256', side_effect=AssertionError('hashing a corrupted inventory')):
                with self.assertRaisesRegex(SearchError, 'lock differs'):
                    acquire_selected(plan, config=config)
            cache_lock.write_bytes(original_lock)

            warm = acquire_selected(plan, config=config, job_directory=Path(directory)/'warm')
            self.assertEqual(warm['actual_download_bytes'], 0)
            self.assertEqual(warm['manifest_sha256'], acquired['manifest_sha256'])
            opener.return_value.open.assert_called_once()


def test_only_measured_side_table_has_static_fixture_admission(tmp_path):
    source = load_registry().get(SOURCE_ID)
    provider = MolmoProvider(CatalogStore(tmp_path), source)
    parameters = {'source_physics_policy': 'replace_visual_only', 'proxy_tolerance_m': .003,
                  'collision_method': 'box_proxy',
                  'static_proxy': {'size_m': [.34, .28, .02], 'position_m': [0., -.1, .14116],
                                   'orientation_wxyz': [1., 0., 0., 0.]},
                  'support_surfaces': {'top': {'min_xy': [-.15, -.23], 'max_xy': [.15, .03], 'z_m': .15116}}}
    config = config_fixture(tmp_path)
    for asset_id in ('Side_Table_313_1', 'ArmChair_213_1'):
        ref = AssetRef(SOURCE_ID, asset_id, REVISION)
        plan = make_plan(ref, 'static_fixture_v1', parameters, record=provider.resolve(ref),
                         config=config, runtime=runtime_fixture())
        assert plan['ready_to_fetch'] == (asset_id == 'Side_Table_313_1'), plan['blocking_reasons']

    ref = AssetRef(SOURCE_ID, 'Side_Table_313_1', REVISION)
    parameters['static_proxy']['size_m'] = [4., 4., .02]
    oversized = make_plan(ref, 'static_fixture_v1', parameters, record=provider.resolve(ref),
                          config=config, runtime=runtime_fixture())
    assert not oversized['ready_to_fetch']
