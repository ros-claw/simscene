"""Local projection of three reviewed multi-layer SimReady packages."""
import time

from .base import Provider, ProviderPage
from .hf_manifest import declared_license
from .reviewed_visual import availability, descriptor, load_pins
from ..models import AssetRecord, AssetRef
from ..network import MetadataError

SOURCE_ID = 'physicl-simready'
REPOSITORY = 'physicl/simready-assets'
REVISION = '7f093aba7523e6f727e4c4a9048ff14a9c9657bd'
PINS_SHA = '6635dbf2a2c4ec97855f804a66b5c12cc2a544838df2e16790ca7004a01a9d2a'
NAMES = ('coffee_mug_0986239d', 'cereal_bowl_5fcfcc3e', 'breakfast_pastry_62f04f0b')


def validate_source(source):
    entries = [(e.path, e.format, e.revision) for e in source.metadata_entries]
    expected = [(key + '/com.nvidia.simready.packaging.json', 'json', REVISION) for key in NAMES]
    if (source.source_id != SOURCE_ID or source.repository != REPOSITORY or source.default_enabled
            or source.adapter != 'physicl' or source.acquisition_granularity != 'dependency_closure'
            or entries != expected):
        raise ValueError('Physicl requires the three pinned optional package descriptors')


def _record(ref):
    key = ref.asset_id
    if key not in NAMES or ref != AssetRef(SOURCE_ID, key, REVISION):
        raise ValueError('Physicl selection is outside the reviewed packages')
    row = load_pins('physicl.yaml', PINS_SHA)[key]
    package = descriptor(REPOSITORY, REVISION, key, f'usd/{key}.usda', row['files'])
    license = declared_license('CC-BY-4.0', basis='individual_package_descriptor')
    license.update(attribution='Asset by Physicl (physicl.ai), CC BY 4.0',
                   license_url='https://creativecommons.org/licenses/by/4.0/',
                   changes='Visual copy localized with source physics removed. Original package notices retained.')
    return AssetRecord(
        ref=ref, title=row['title'], tags=(*row['tags'], key), category=row['title'].lower(),
        format='usd', entry_path=package['path'], license=license, availability=availability(package),
        dimensions_m=row['dimensions_m'], evidence_level='inspected',
        capabilities={'reviewed_visual_prop': {'value': True, 'evidence': 'inspected'}},
        provenance={'repository': REPOSITORY, 'metadata_revision': REVISION, 'package_id': row['package_id'],
                    'dimension_basis': 'OpenUSD default/render bounds in metres',
                    'scope': 'Pinned root, BOM members except previews, both notices and root metadata. '
                             'Conformance and physical simulation are unverified.'})


def selected_package(ref):
    record = _record(ref)
    return record.availability['acquisition'], record.license


class PhysiclProvider(Provider):
    source_id = SOURCE_ID
    snapshot = f'{REVISION}:{PINS_SHA}:physicl-v1'

    def __init__(self, store, source):
        validate_source(source)
        self.source = source
        self.store = store
        self.configure(time.monotonic() + 12, [])

    def refresh(self):
        records = [_record(AssetRef(SOURCE_ID, key, REVISION)) for key in NAMES]
        self.check_deadline()
        self.store.replace_index(SOURCE_ID, records, self.snapshot)
        return {'source_id': SOURCE_ID, 'snapshot': self.snapshot, 'records': len(records),
                'metadata_bytes': 0, 'model_bytes': 0}

    def search(self, request):
        if self.store.snapshot(SOURCE_ID) != self.snapshot:
            self.refresh()
        records, marker = self.store.search(SOURCE_ID, request.query, limit=len(NAMES),
                                            revision=REVISION, include_snapshot=True)
        if marker != self.snapshot:
            raise MetadataError('Physicl selection changed during search')
        self.check_deadline()
        return ProviderPage(records, marker, indexed=True)

    def resolve(self, ref):
        if self.source.state not in {'audited', 'enabled'}:
            raise ValueError('Physicl is not admitted')
        return _record(ref)
