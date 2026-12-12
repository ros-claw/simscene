"""Pinned bilingual Daily index and a small reviewed visual-only selection."""
import hashlib
import re

from . import reviewed_visual
from .hf_manifest import HFManifestProvider, declared_license, safe_path
from ..models import AssetRecord, AssetRef

SOURCE_ID = 'usdcraft-daily'
REPOSITORY = 'nvidia/USDCraft-Daily-10K'
REVISION = '132c66e15cc7dec16ee327d0db312d591319ec33'
MANIFEST_BYTES = 5622587
MANIFEST_SHA = '3c652d000f0ac077b7d155ef775b26113c80b5450898b0ca5ef62dd93ec448f7'
PINS_SHA = 'ca86d141763f9d62374ac319905a2ba639e6a2b67a2e375a8fc6d1a07788ac63'
COUNTS = ('part_count', 'joint_count', 'rigid', 'volume_deformable', 'surface_deformable')


def validate_source(source):
    entries = [(e.path, e.format, e.size_bytes, e.revision) for e in source.metadata_entries]
    if (source.source_id != SOURCE_ID or source.repository != REPOSITORY or source.default_enabled
            or source.adapter != 'usdcraft_daily' or source.acquisition_granularity != 'dependency_closure'
            or entries != [('manifest.csv', 'csv', MANIFEST_BYTES, REVISION)]):
        raise ValueError('Daily requires the reviewed optional manifest at its exact revision')


def _pins():
    return reviewed_visual.load_pins('usdcraft_daily.yaml', PINS_SHA)


def _descriptor(pin):
    return reviewed_visual.descriptor(REPOSITORY, REVISION, pin['folder'], 'physx/model.usdc', pin['files'])


def _license(reviewed):
    return declared_license('Apache-2.0', basis=('individual_package_descriptor' if reviewed
                                                 else 'pinned_USDCraft_Daily_dataset_card'))


def selected_package(ref):
    pin = _pins().get(ref.asset_id)
    if not pin or ref != AssetRef(SOURCE_ID, ref.asset_id, REVISION):
        raise ValueError('Daily selection is outside the five reviewed visual packages')
    return _descriptor(pin), _license(True)


class DailyProvider(HFManifestProvider):
    index_marker = f'{REVISION}:{MANIFEST_SHA}:{PINS_SHA}:daily-v1'

    def __init__(self, store, source, **kwargs):
        validate_source(source)
        super().__init__(store, source, **kwargs)
        self.pins = _pins()

    def _valid_snapshot(self, snapshot):
        return snapshot == self.index_marker

    def snapshot_identity(self, payload):
        return self.index_marker

    def _candidate_ids(self, request):
        # Broad queries such as RIGID have far more hits than the candidate cap.
        return tuple(self.pins) if 'reviewed_visual_prop' in request.required_capabilities else None

    def rows(self, payload):
        if len(payload) != MANIFEST_BYTES or hashlib.sha256(payload).hexdigest() != MANIFEST_SHA:
            raise ValueError('Daily manifest bytes differ from the reviewed index')
        yield from super().rows(payload)

    def _record(self, row):
        key = row['object_id']
        match = re.fullmatch(r'ds[23]_(V[0-9]{4})_((?:r2_)?[0-9]{2})', key)
        path = safe_path(row['path'])
        parts = path.split('/')
        if (not match or len(parts) != 4 or parts[0] != 'deformable'
                or not parts[1].startswith(row['family'] + '_') or match[1] != row['category_id']
                or not parts[2].startswith(match[1] + '_') or not parts[3].startswith(match[2] + '_')
                or not re.fullmatch('[0-9a-f]{64}', row['physx_sha256'])):
            raise ValueError('invalid Daily identity or path')
        counts = {field: int(row[field]) for field in COUNTS}
        flags = {'RIGID': counts['rigid'] > 0, 'SURFACE': counts['surface_deformable'] > 0,
                 'VOLUME': counts['volume_deformable'] > 0, 'ROD': row['rod'] == 'true'}
        if (counts['part_count'] < 1 or min(counts.values()) < 0 or row['rod'] not in ('true', 'false')
                or row['mechanisms'] != '|'.join(sorted(k for k, v in flags.items() if v))):
            raise ValueError('inconsistent Daily mechanism declarations')
        single = (row['mechanisms'] == 'RIGID' and counts['part_count'] == counts['rigid'] == 1
                  and counts['joint_count'] == 0)
        pin = self.pins.get(key)
        availability = {'status': 'metadata_only', 'reason': 'outside_reviewed_visual_selection'}
        if pin:
            descriptor = _descriptor(pin)
            if (not single or pin['folder'] != path or not any(
                    f['path'] == descriptor['path'] and f['sha256'] == row['physx_sha256']
                    for f in descriptor['files'])):
                raise ValueError('Daily row differs from reviewed package')
            availability = reviewed_visual.availability(descriptor)

        def declared(value):
            return {'value': value, 'evidence': 'declared'}

        return AssetRecord(
            ref=AssetRef(SOURCE_ID, key, REVISION), format='usd', title=row['title'], category=row['category'],
            tags=(row['category_zh'], key, row['family'], *row['mechanisms'].split('|')),
            entry_path=path + '/physx/model.usdc', license=_license(bool(pin)), availability=availability,
            dimensions_m=pin['dimensions_m'] if pin else None, evidence_level='inspected' if pin else 'declared',
            physics={k: declared(v) for k, v in counts.items()},
            capabilities={'declared_single_rigid': declared(single), 'declared_rod': declared(flags['ROD']),
                          'declared_volume_deformable': declared(flags['VOLUME']),
                          'declared_surface_deformable': declared(flags['SURFACE']),
                          'reviewed_visual_prop': {'value': bool(pin), 'evidence': 'inspected'}},
            provenance={'repository': REPOSITORY, 'metadata_revision': REVISION, 'category_zh': row['category_zh'],
                        'mechanisms': row['mechanisms'], 'root_sha256': row['physx_sha256'],
                        'dimension_basis': 'OpenUSD default/render bounds in metres' if pin else None})

    def resolve(self, ref):
        if ref.source_id != SOURCE_ID or ref.revision != REVISION or ref.variant_id is not None:
            raise ValueError('Daily requires a pinned object without variant overrides')
        return self.store.get(ref, require_snapshot_prefix=self.index_marker,
                              require_snapshot_suffix=self.index_marker)
