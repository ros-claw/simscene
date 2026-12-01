import hashlib
import io
from pathlib import Path

import pytest

from simscene.catalog.network import MetadataError
from simscene.catalog.providers import amara
from simscene.catalog.registry import load_registry
from simscene.catalog.store import CatalogStore
from simscene.catalog.models import SearchRequest


def _parquet(rows):
    pyarrow = pytest.importorskip('pyarrow')
    from pyarrow import parquet
    stream = io.BytesIO()
    parquet.write_table(pyarrow.Table.from_pylist(rows), stream)
    return stream.getvalue()


def _indexes(monkeypatch, manifest_ids=('a_b', 'c_d')):
    indexes = {'index.parquet': _parquet([
        {'asset_name': name, 'brief_description': title, 'asset_description': 'Wood under warm lighting',
         'aabb_x': .4, 'aabb_y': .3, 'aabb_z': .2, 'anchor_x': -.2, 'anchor_y': 0., 'anchor_z': -.1,
         'watertight_percent': 78.5, 'collision_volume_ratio': 1.1}
        for name, title in [('a_b', 'Oak side table'), ('c_d', 'Bedside cabinet')]
    ]), 'manifest.parquet': _parquet([
        {'asset_id': name, 'top_category': 'Domestic Furniture', 'sub_category': 'Tables',
         'mesh_shard': 4} for name in manifest_ids
    ])}
    monkeypatch.setattr(amara, 'EXPECTED_ROWS', 2)
    monkeypatch.setattr(amara, 'PINS',
                        {path: (len(data), hashlib.sha256(data).hexdigest()) for path, data in indexes.items()})
    calls = []

    def fetch(url, *, max_bytes, ledger, **kwargs):
        calls.append(url)
        data = indexes[Path(url).name]
        assert max_bytes == len(data)
        ledger.append({'category': 'metadata', 'bytes': len(data)})
        return data

    monkeypatch.setattr(amara, 'fetch_metadata', fetch)
    return calls


def _provider(tmp_path):
    return amara.AmaraProvider(CatalogStore(tmp_path), load_registry().get(amara.SOURCE_ID), max_index_bytes=16*1024**2)


def test_amara_search_uses_two_metadata_files_and_stays_metadata_only(tmp_path, monkeypatch):
    provider = _provider(tmp_path)
    calls = _indexes(monkeypatch)
    result = provider.refresh()
    assert result['records'] == 2 and result['model_bytes'] == 0
    assert len(calls) == 2
    page = provider.search(SearchRequest('oak warm lighting'))
    assert page.indexed and page.bytes_read == 0
    record = page.items[0]
    assert record.title == 'Oak side table'
    assert record.preview is None and record.entry_path is None
    assert record.availability['status'] == 'metadata_only'
    assert record.dimensions_m is None and not record.capabilities
    assert record.provenance['geometry']['generated_aabb_m'] == [.4, .3, .2]
    assert len(calls) == 2


@pytest.mark.parametrize('ids', [('a_b', 'a_b'), ('a_b', 'unmatched')])
def test_amara_bad_join_does_not_replace_index(tmp_path, monkeypatch, ids):
    provider = _provider(tmp_path)
    _indexes(monkeypatch)
    before = provider.refresh()['snapshot']
    _indexes(monkeypatch, ids)
    with pytest.raises(MetadataError, match='join|identity'):
        provider.refresh()
    assert provider.store.snapshot(amara.SOURCE_ID) == before


def test_amara_low_metadata_budget_prevents_requests(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(amara, 'fetch_metadata', lambda *args, **kwargs: calls.append(args))
    provider = _provider(tmp_path)
    provider.max_index_bytes = 1
    with pytest.raises(MetadataError, match='budget'):
        provider.refresh()
    assert calls == []


def test_amara_metadata_record_cannot_start_an_asset_plan(tmp_path):
    from simscene.acquisition.plans import make_plan
    from simscene.catalog.models import AssetRecord, AssetRef

    ref = AssetRef(amara.SOURCE_ID, 'lamp', amara.REVISION)
    record = AssetRecord(ref=ref, title='Lamp', format='glb',
                         license={'status': 'known', 'license': 'CC-BY-4.0'},
                         availability={'status': 'metadata_only'})
    runtime = {'target': {'engine': 'fixture'}, 'installation': {}, 'converter': {}}
    config = {'home': str(tmp_path), 'unpacked_bytes': 1000, 'staging_bytes': 2000,
              'asset_download_bytes': 1000}
    plan = make_plan(ref, parameters={'source_physics_policy': 'replace_visual_only',
                                    'proxy_tolerance_m': .005},
                     record=record, runtime=runtime, config=config)
    assert not plan['ready_to_fetch'] and plan['acquisition'] == {}
    assert plan['blocking_reasons'] == [
        {'code': 'source_unavailable', 'detail': 'Catalog metadata only. A bounded single-asset download is unavailable.'}
    ]
