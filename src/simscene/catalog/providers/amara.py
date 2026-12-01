"""Pinned Amara descriptions and generated geometry, with metadata-only access."""
import hashlib
import math
import time

from .base import Provider, ProviderPage
from .hf_manifest import declared_license
from ..models import AssetRecord, AssetRef
from ..network import MetadataError, fetch_metadata

SOURCE_ID = 'amara-spatial-10k'
REPOSITORY = 'ZeroOneCreative/amara-spatial-10k'
REVISION = '84b55a562bf2c98dd5e47d71b6339edac56870f8'
PINS = {
    'index.parquet': (5639788, 'f8c8c1d2b967f678cd9a8d1d33a5ffe20096edf55a912ae3f80f37f5e8cdf753'),
    'manifest.parquet': (399198, 'cbd3be0494680b1c601f3c16f0d8a92b9aac9071eef71db152e84ec17635272c'),
}
EXPECTED_ROWS = 10071
AABB_FIELDS = ('aabb_x', 'aabb_y', 'aabb_z')
ANCHOR_FIELDS = ('anchor_x', 'anchor_y', 'anchor_z')
QUALITY_FIELDS = ('watertight_percent', 'collision_volume_ratio')
INDEX_FIELDS = ('asset_name', 'brief_description', 'asset_description', *AABB_FIELDS, *ANCHOR_FIELDS, *QUALITY_FIELDS)
MANIFEST_FIELDS = ('asset_id', 'top_category', 'sub_category', 'mesh_shard')
CARD = f'https://huggingface.co/datasets/{REPOSITORY}/blob/{REVISION}/README.md'


def validate_amara_source(source):
    entries = [(entry.path, entry.size_bytes, entry.format, entry.revision) for entry in source.metadata_entries]
    expected = [(name, size, 'parquet', REVISION) for name, (size, _) in PINS.items()]
    if (source.source_id != SOURCE_ID or source.repository != REPOSITORY or entries != expected
            or source.default_enabled or source.acquisition_granularity is not None):
        raise ValueError('Amara requires its two pinned metadata-only Parquet indexes')


def _text(value, limit):
    if not isinstance(value, str) or not 0 < len(value) <= limit or not value.isprintable() or not value.strip():
        raise ValueError('invalid projected Amara text field')
    return value


def _rows(arrow, parquet, payload, fields, key):
    table = parquet.ParquetFile(arrow.BufferReader(payload))
    if table.metadata.num_rows != EXPECTED_ROWS or not set(fields) <= set(table.schema_arrow.names):
        raise ValueError('Amara index row count or projected fields differ')
    rows = {}
    for batch in table.iter_batches(batch_size=512, columns=fields, use_threads=False):
        for row in batch.to_pylist():
            identifier = _text(row[key], 160)
            if '/' in identifier or '\\' in identifier or identifier in rows:
                raise ValueError('duplicate or invalid Amara join identity')
            rows[identifier] = row
    if len(rows) != EXPECTED_ROWS:
        raise ValueError('Amara decoded row count differs')
    return rows


def _record(identifier, index, manifest):
    title = _text(index['brief_description'], 100)
    description = _text(index['asset_description'], 1024)
    category = _text(manifest['top_category'], 100)
    subcategory = _text(manifest['sub_category'], 100)
    shard = manifest['mesh_shard']
    if type(shard) is not int or shard < 0:
        raise ValueError('invalid Amara declared shard number')
    values = {key: index[key] for key in (*AABB_FIELDS, *ANCHOR_FIELDS, *QUALITY_FIELDS)}
    if (any(type(value) not in (float, int) or not math.isfinite(value) for value in values.values())
            or any(values[key] <= 0 for key in AABB_FIELDS)):
        raise ValueError('invalid Amara generated geometry')
    license_info = declared_license('CC-BY-4.0', basis='pinned_Amara_dataset_card')
    license_info['card_url'] = CARD
    return AssetRecord(
        ref=AssetRef(SOURCE_ID, identifier, REVISION),
        title=title, category=category, tags=(subcategory, identifier, description),
        format='glb', license=license_info, evidence_level='declared', capabilities={},
        availability={'status': 'metadata_only', 'granularity': None, 'files_complete': False,
                      'reason': 'no_verified_single_asset_delivery'},
        provenance={'repository': REPOSITORY, 'metadata_revision': REVISION, 'subcategory': subcategory,
                    'description': description, 'declared_mesh_shard': shard,
                    'geometry': {'generated_aabb_m': [values[k] for k in AABB_FIELDS],
                                 'declared_anchor_m': [values[k] for k in ANCHOR_FIELDS],
                                 'estimated_scale': True,
                                 'quality': {k: values[k] for k in QUALITY_FIELDS}}},
    )


class AmaraProvider(Provider):
    def __init__(self, store, source, *, max_index_bytes):
        validate_amara_source(source)
        self.store = store
        self.source_id = source.source_id
        self.max_index_bytes = max_index_bytes
        self.configure(time.monotonic() + 12, [])

    @property
    def index_marker(self):
        return REVISION + ':' + hashlib.sha256(''.join(pin[1] for pin in PINS.values()).encode()).hexdigest() + ':amara-v1'

    @property
    def snapshot(self):
        marker = self.store.snapshot(self.source_id)
        return marker if marker == self.index_marker else 'index_not_refreshed'

    def refresh(self):
        total_bytes = sum(size for size, _ in PINS.values())
        if total_bytes > self.max_index_bytes:
            raise MetadataError('Amara Parquet indexes exceed the metadata budget', code='budget_exceeded')
        try:
            import pyarrow
            import pyarrow.parquet as parquet
        except ImportError as error:
            raise MetadataError('Amara refresh requires the optional rosclaw-simscene[amara] dependency',
                                code='metadata_dependency_missing') from error
        downloaded = {}
        for path, (size, digest) in PINS.items():
            url = f'https://huggingface.co/datasets/{REPOSITORY}/resolve/{REVISION}/{path}'
            payload = fetch_metadata(url, deadline=self.deadline, max_bytes=size, ledger=self.ledger)
            if len(payload) != size or hashlib.sha256(payload).hexdigest() != digest:
                raise MetadataError('Amara metadata differs from the pinned Parquet bytes',
                                    code='metadata_schema_changed')
            downloaded[path] = payload
        try:
            index = _rows(pyarrow, parquet, downloaded['index.parquet'], INDEX_FIELDS, 'asset_name')
            manifest = _rows(pyarrow, parquet, downloaded['manifest.parquet'], MANIFEST_FIELDS, 'asset_id')
            if manifest.keys() != index.keys():
                raise ValueError('Amara metadata join is not one-to-one')
            records = []
            for key, row in index.items():
                self.check_deadline()
                records.append(_record(key, row, manifest[key]))
        except (ValueError, TypeError, KeyError) as error:
            raise MetadataError(str(error), code='metadata_schema_changed') from None
        self.check_deadline()
        self.store.replace_index(self.source_id, records, self.index_marker)
        return {'source_id': self.source_id, 'snapshot': self.index_marker, 'records': len(records),
                'metadata_bytes': total_bytes, 'model_bytes': 0}

    def search(self, request):
        start = len(self.ledger)
        self.check_deadline()
        if self.snapshot == 'index_not_refreshed':
            self.refresh()
        records, marker = self.store.search(self.source_id, request.query, limit=100,
                                            revision=REVISION, include_snapshot=True)
        if marker != self.index_marker:
            raise MetadataError('Amara metadata index changed during search')
        self.check_deadline()
        size = sum(entry.get('bytes', 0) for entry in self.ledger[start:] if entry.get('category') == 'metadata')
        return ProviderPage(records, marker, bytes_read=size,
                            warnings=(() if self.store.fts else ('fts5_unavailable',)), indexed=True)
