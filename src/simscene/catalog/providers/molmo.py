"""Curated Isaac THOR assets from eight bounded MolmoSpaces archives."""
import hashlib
from importlib import resources
import time

import yaml

from .base import Provider, ProviderPage
from .hf_manifest import declared_license
from ..models import AssetRecord, AssetRef
from ..network import MetadataError


SOURCE_ID = 'molmospaces-thor'
REPOSITORY = 'allenai/molmospaces'
REVISION = '5f802a46816ffc3520e59b5ef49fa8dafee8eeca'
INDEX_PATH = 'isaac__objects__thor__20260128/pkgs-00000-of-00001.parquet'
INDEX_BYTES = 12190
INDEX_SHA256 = '0d82396aacea6713e5645de54262d3b7e665870cb58fce40fcf9c5117772dbe8'
PROJECTION_BYTES = 4704
PROJECTION_SHA256 = '41f1d8de33640193a6124cddaf2a477a3502d4b83d672f3e688689a99dc4407c'
SNAPSHOT = f'{REVISION}:{PROJECTION_SHA256}:molmo-thor-v1'
BASE = f'https://huggingface.co/datasets/{REPOSITORY}/resolve/{REVISION}/'
SHARD_PATH = 'isaac/objects/thor/20260128/shards/00000.tar'
SHARD_BYTES = 1097823744
SHARD_XET = '65f0438d9e95b37fed7c38040b1b512c742d610ffa84f6deebb19d666db8218d'
SHARD_URL = BASE + SHARD_PATH
CARD_URL = BASE + 'README.md'
CARD_SHA256 = 'c6f0fa4fc11e88d6e9a95689d4cdd386b3f532faeabd0e0731f1b9527c5ea71d'
LICENSE_URL = 'https://creativecommons.org/licenses/by/4.0/'
LICENSE_DECLARATION = ('https://github.com/allenai/molmospaces/blob/'
                       '17182619801e91367d20ae823fb5fec3d311166c/molmo_spaces/utils/license_utils.py')
ACQUISITION_KIND = 'hf_molmo_archive'


def validate_molmo_source(source):
    entries = source.metadata_entries
    if (source.source_id != SOURCE_ID or source.repository != REPOSITORY or len(entries) != 1
            or (entries[0].path, entries[0].format, entries[0].revision, entries[0].size_bytes)
            != (INDEX_PATH, 'parquet', REVISION, INDEX_BYTES)):
        raise ValueError('MolmoSpaces THOR requires its exact pinned source and archive index')


def load_projection():
    resource = resources.files('simscene.catalog').joinpath('data/molmo_thor.yaml')
    with resource.open('rb') as stream:
        payload = stream.read(PROJECTION_BYTES+1)
    if len(payload) != PROJECTION_BYTES or hashlib.sha256(payload).hexdigest() != PROJECTION_SHA256:
        raise MetadataError('bundled MolmoSpaces THOR projection failed its content check')
    data = yaml.safe_load(payload)
    if data.get('schema_version') != 1 or data.get('index_sha256') != INDEX_SHA256 or len(data.get('assets', [])) != 8:
        raise MetadataError('bundled MolmoSpaces THOR projection has an unsupported schema')
    return data['assets']


def asset_record(row):
    asset_id = row['asset_id']
    root = f'{asset_id}/{asset_id}.usda'
    archive = row['archive']
    descriptor = {'kind': ACQUISITION_KIND, 'repository': REPOSITORY, 'revision': REVISION,
                  'path': root, 'archive': archive, 'files': row['files'], 'files_complete': True}
    license_info = declared_license('CC-BY-4.0', basis='pinned_Ai2_THOR_object_license')
    license_info.update(license_url=LICENSE_URL, card_url=CARD_URL, card_sha256=CARD_SHA256,
                        attribution='Allen Institute for AI (Ai2)', source_declaration=LICENSE_DECLARATION)
    return AssetRecord(
        ref=AssetRef(SOURCE_ID, asset_id, REVISION), title=row['title'], category=row['category'],
        tags=(*row['tags'], asset_id), format='usda', entry_path=root, license=license_info,
        availability={'status': 'declared', 'granularity': 'asset_package' if archive['object_count'] == 1 else 'category_archive',
                      'estimated_download_bytes': archive['size'], 'files_complete': True, 'acquisition': descriptor},
        provenance={'repository': REPOSITORY, 'metadata_revision': REVISION, 'upstream_object_id': asset_id,
                    'upstream_package_index_sha256': INDEX_SHA256, 'projection_sha256': PROJECTION_SHA256,
                    'archive_member_count_objects': archive['object_count'],
                    'representation': 'Ai2 THOR Isaac 20260128 default collider USD',
                    'source_stage': {'default_prim': '/' + asset_id, 'up_axis': 'Z', 'meters_per_unit': 1.0,
                                     'evidence': 'inspected'},
                    'admission_scope': 'Selected default USD and its local textures. Visual-only preparation.'},
        evidence_level='inspected', capabilities={},
    )


def selected_record(ref, records):
    if ref.source_id != SOURCE_ID or ref.revision != REVISION or ref.variant_id is not None:
        raise ValueError('MolmoSpaces THOR selection differs from the pinned curated release')
    for record in records:
        if record.ref == ref:
            return record
    raise ValueError('MolmoSpaces THOR object is outside the curated collection')


class MolmoProvider(Provider):
    source_id = SOURCE_ID
    snapshot = SNAPSHOT

    def __init__(self, store, source):
        validate_molmo_source(source)
        self.store = store
        self.source = source
        self.configure(time.monotonic()+12, [])

    def refresh(self):
        records = [asset_record(row) for row in load_projection()]
        self.check_deadline()
        self.store.replace_index(self.source_id, records, self.snapshot)
        return {'source_id': self.source_id, 'snapshot': self.snapshot, 'records': len(records),
                'metadata_bytes': 0, 'local_metadata_bytes': PROJECTION_BYTES, 'model_bytes': 0}

    def search(self, request):
        if self.store.snapshot(self.source_id) != self.snapshot:
            self.refresh()
        records, snapshot = self.store.search(self.source_id, request.query, limit=8,
                                              revision=REVISION, include_snapshot=True)
        if snapshot != self.snapshot:
            raise MetadataError('MolmoSpaces THOR index changed during search')
        self.check_deadline()
        return ProviderPage(tuple(records), snapshot, warnings=(() if self.store.fts else ('fts5_unavailable',)),
                            indexed=True)

    def resolve(self, ref):
        if self.source.state not in {'audited', 'enabled'}:
            raise ValueError('MolmoSpaces THOR is not admitted')
        return selected_record(ref, (asset_record(row) for row in load_projection()))
