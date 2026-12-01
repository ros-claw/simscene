"""Pinned NeoWorld catalog rows and opt-in selected metadata."""
from dataclasses import replace
import hashlib
import json
import math
import re
from urllib.parse import quote

from .hf_manifest import HFManifestProvider, declared_license
from ..models import AssetRecord, AssetRef
from ..network import MetadataError, fetch_metadata

SOURCE_ID = 'neoworld-10k'
REPOSITORY = 'Doxi-AI/NeoWorld-10K'
REVISION = '2ce0608fac64c3f35b084447deaf395f1a1a9b66'
MANIFEST_PATH = 'manifest.jsonl'
MANIFEST_SHA256 = '8d18bc34cca79bbcf65ba05836dad2699fa2196cc42d77cf04375dc8a1ea1774'
PROJECTION = ':neoworld-v1'
ACQUISITION_KIND = 'hf_neoworld_usdz'
SIDECAR_MAX_BYTES = 2 * 1024**2
ATTRIBUTION_FILES = {
    'LICENSE': (18657, '9ba9550ad48438d0836ddab3da480b3b69ffa0aac7b7878b5a0039e7ab429411'),
    'README.md': (10230, '4915fc39994d79baaad752289f04eb16275f44dc98cf5f9389bf837fbedfe3c0'),
}
REPRESENTATIONS = {
    'usd': 'object.usdz',
    'mesh': 'object.glb',
    'urdf': 'object.urdf',
    'annotations': 'articulation.json',
    'physics': 'physics.json',
}
ARTICULATED_PROFILES = {'articulated_prop_v1', 'articulated_prop_v2'}


def object_folder(object_id):
    if not isinstance(object_id, str) or len(object_id) > 100 or not re.fullmatch(
            r'[a-z0-9_]+-[0-9a-f]{10}--[0-9]{5}', object_id):
        raise ValueError('invalid NeoWorld object ID')
    return 'objects/' + object_id


def _short(value, *, limit=160):
    return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable() and bool(value.strip())


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _dimensions(annotation):
    frame = annotation.get('coordinates') or {}
    value = (annotation.get('bbox_object') or {}).get('dimensions')
    if (frame.get('units') == 'm' and frame.get('up_axis') == '+z' and isinstance(value, list)
            and len(value) == 3 and all(_finite(x) and x > 0 for x in value)):
        return value
    return None


def summarize_sidecars(annotation, physics, object_id):
    """Project the few selected sidecar facts used in plans and agent decisions."""
    if (not isinstance(annotation, dict) or annotation.get('format') != 'neoworld_object_dataset'
            or annotation.get('version') != 2 or annotation.get('object_id') != object_id
            or not isinstance(physics, dict) or physics.get('schema_version') != 1
            or physics.get('object_id') != object_id):
        raise ValueError('NeoWorld sidecar schema or object identity differs')
    links, joints = annotation.get('links'), annotation.get('joints')
    if (not isinstance(links, list) or not 1 <= len(links) <= 128
            or not isinstance(joints, list) or len(joints) > 128
            or not isinstance(physics.get('joints'), dict)):
        raise ValueError('invalid NeoWorld selected articulation graph')
    link_names = [row.get('name') if isinstance(row, dict) else None for row in links]
    joint_names = [row.get('name') if isinstance(row, dict) else None for row in joints]
    if (not all(_short(name) for name in [*link_names, *joint_names])
            or len(set(link_names)) != len(link_names) or len(set(joint_names)) != len(joint_names)
            or annotation.get('root_link') not in link_names):
        raise ValueError('invalid NeoWorld link or joint IDs')
    movable, mimic = [], []
    for row in joints:
        name, kind = row['name'], row.get('joint_type')
        if (not _short(kind) or row.get('parent') not in link_names or row.get('child') not in link_names
                or row.get('child') == row.get('parent')):
            raise ValueError('invalid NeoWorld joint type or endpoints')
        if kind != 'fixed':
            movable.append(kind)
        urdf = row.get('urdf') or {}
        physical = physics['joints'].get(name) or {}
        if not isinstance(urdf, dict) or not isinstance(physical, dict):
            raise ValueError('invalid NeoWorld joint detail')
        relationships = [item['mimic'] for item in (row, urdf, physical) if item.get('mimic') is not None]
        if not relationships:
            continue
        if any(item != relationships[0] for item in relationships):
            raise ValueError('NeoWorld sidecars disagree on mimic')
        relation = relationships[0]
        if (not isinstance(relation, dict) or relation.get('joint') not in joint_names
                or relation['joint'] == name or not _finite(relation.get('multiplier'))
                or not _finite(relation.get('offset'))):
            raise ValueError('invalid NeoWorld mimic declaration')
        mimic.append({'joint': name, 'driver': relation['joint'], 'multiplier': relation['multiplier'],
                      'offset': relation['offset']})
    coordinates = annotation.get('coordinates') or {}
    source = annotation.get('source') or {}
    compact = {'link_count': len(links), 'joint_count': len(joints), 'movable_joint_count': len(movable),
               'movable_joint_types': sorted(set(movable)), 'root_link': annotation['root_link'],
               'mimic': mimic, 'declared_dimensions_m': _dimensions(annotation),
               'evidence': 'declared', 'runtime_verified': False}
    for key, value in {
        'articulation_authority': annotation.get('authority'), 'quality_verdict': annotation.get('quality_verdict'),
        'metric_scale': coordinates.get('metric_scale'), 'up_axis': coordinates.get('up_axis'),
        'physics_authority': physics.get('authority'), 'physics_frame': physics.get('frame'),
        'object_source_license': source.get('license'),
    }.items():
        if _short(value):
            compact[key] = value
    return compact


def _selected_entries(raw, selected):
    data = json.loads(raw)
    if not isinstance(data, list) or len(data) > 48 or not all(isinstance(item, dict) for item in data):
        raise ValueError('invalid NeoWorld object-tree metadata')
    rows = {}
    for item in data:
        path = item.get('path')
        if not isinstance(path, str) or path not in selected:
            continue
        size = item.get('size')
        if item.get('type') != 'file' or path in rows or type(size) is not int or size <= 0:
            raise ValueError('invalid NeoWorld selected object-tree file')
        rows[path] = item
    if rows.keys() != selected:
        raise ValueError('NeoWorld object is missing a required USDZ or sidecar')
    return rows


def _verify_selected_bytes(data, entry):
    lfs = entry.get('lfs')
    if lfs is None:
        git_blob = f'blob {len(data)}\0'.encode() + data
        valid = entry.get('oid') == hashlib.sha1(git_blob).hexdigest()
    else:
        valid = lfs.get('size') == len(data) and lfs.get('oid') == hashlib.sha256(data).hexdigest()
    if len(data) != entry['size'] or not valid:
        raise ValueError('NeoWorld sidecar does not match its pinned tree blob')


class NeoWorldProvider(HFManifestProvider):
    """Index compact rows only. Selected details retrieve two metadata sidecars."""

    manifest_sha256 = MANIFEST_SHA256

    def __init__(self, store, source, **kwargs):
        super().__init__(store, source, **kwargs)
        if (source.source_id != SOURCE_ID or source.repository != REPOSITORY or len(source.metadata_entries) != 1
                or (self.entry.path, self.entry.format, self.entry.revision) != (MANIFEST_PATH, 'jsonl', REVISION)):
            raise ValueError('NeoWorld requires its exact pinned source and manifest')

    @property
    def index_marker(self):
        return REVISION + ':' + self.manifest_sha256 + PROJECTION

    def _valid_snapshot(self, snapshot):
        return snapshot == self.index_marker

    def snapshot_identity(self, payload):
        if hashlib.sha256(payload).hexdigest() != self.manifest_sha256:
            raise MetadataError('NeoWorld manifest SHA256 differs from the pinned release')
        return self.index_marker

    def _record(self, row):
        if not isinstance(row, dict):
            raise ValueError('invalid NeoWorld manifest row')
        object_id = row['object_id']
        folder = object_folder(object_id)
        labels = {name: row[name] for name in ('category', 'category_name', 'domain', 'family', 'subfamily')}
        materials = row['material_categories']
        counts = {name: row[name] for name in ('part_count', 'joint_count')}
        if (not all(_short(value) for value in labels.values())
                or not isinstance(materials, list) or len(materials) > 24
                or not all(_short(item) for item in materials)
                or not all(type(value) is int and 0 <= value <= 128 for value in counts.values())
                or counts['part_count'] == 0):
            raise ValueError('invalid NeoWorld manifest facts')
        files = row['files']
        paths = {kind: f'{folder}/{name}' for kind, name in REPRESENTATIONS.items()}
        if not isinstance(files, dict) or any(files.get(kind) != path for kind, path in paths.items()):
            raise ValueError('NeoWorld manifest path differs from the selected object')
        attribution = declared_license('CC-BY-4.0', basis='pinned_NeoWorld_dataset_license')
        attribution.update(license_url=self.url('LICENSE'), card_url=self.url('README.md'))
        return AssetRecord(
            ref=AssetRef(SOURCE_ID, object_id, REVISION), title=labels['category_name'],
            category=labels['category'], tags=tuple(dict.fromkeys([*labels.values(), *materials, object_id])),
            format='usdz', entry_path=paths['usd'], license=attribution,
            physics={name: {'value': value, 'evidence': 'declared'} for name, value in counts.items()},
            availability={'status': 'declared', 'granularity': 'asset_package',
                          'estimated_download_bytes': None, 'files_complete': False},
            provenance={'repository': REPOSITORY, 'metadata_revision': REVISION,
                        'manifest_sha256': self.manifest_sha256, 'classification': labels,
                        'material_categories': materials, 'representations': paths,
                        'model_scope': 'Manifest joint counts include fixed joints. Selected sidecars identify joint types and mimic.'},
            evidence_level='declared', capabilities={},
        )

    def resolve(self, ref):
        if (self.source.state not in {'audited', 'enabled'} or
                ref.source_id != SOURCE_ID or ref.revision != REVISION or ref.variant_id is not None):
            raise ValueError('NeoWorld selection differs from the admitted pinned release')
        ref.validate_selection(huggingface=True)
        folder = object_folder(ref.asset_id)
        record = self.store.get(ref, require_snapshot_prefix=self.index_marker, require_snapshot_suffix=PROJECTION)
        if record.entry_path != f'{folder}/object.usdz':
            raise ValueError('NeoWorld cached selection root differs from its object ID')
        root = record.entry_path
        articulation, physics = (f'{folder}/{name}' for name in ('articulation.json', 'physics.json'))
        max_tree = min(self.max_index_bytes, 64 * 1024)
        response = {}
        tree_url = (self.base_url + '/api/datasets/' + REPOSITORY + '/tree/' + REVISION + '/'
                    + quote(folder, safe='/'))
        try:
            tree = fetch_metadata(tree_url, deadline=self.deadline, max_bytes=max_tree, ledger=self.ledger,
                                  response_metadata=response)
            if response.get('link'):
                raise ValueError('NeoWorld selected tree is unexpectedly paginated')
            entries = _selected_entries(tree, {root, articulation, physics})
            lfs = entries[root].get('lfs')
            if (not isinstance(lfs, dict) or lfs.get('size') != entries[root]['size']
                    or not re.fullmatch(r'[0-9a-f]{64}', str(lfs.get('oid', '')))):
                raise ValueError('NeoWorld USDZ lacks a pinned content hash')
            files = [{'path': root, 'size': entries[root]['size'], 'sha256': lfs['oid']}]
            sidecars = []
            remaining = self.max_index_bytes - len(tree)
            for path in (articulation, physics):
                if entries[path]['size'] > min(SIDECAR_MAX_BYTES, remaining):
                    raise ValueError('NeoWorld selected sidecar exceeds metadata budget')
                data = fetch_metadata(self.url(path), deadline=self.deadline, max_bytes=entries[path]['size'],
                                      ledger=self.ledger)
                _verify_selected_bytes(data, entries[path])
                remaining -= len(data)
                sidecars.append(json.loads(data))
                files.append({'path': path, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
            summary = summarize_sidecars(*sidecars, ref.asset_id)
            self.check_deadline()
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            raise MetadataError('NeoWorld selected tree or sidecars did not verify') from None
        files.extend({'path': path, 'size': size, 'sha256': digest}
                     for path, (size, digest) in ATTRIBUTION_FILES.items())
        files.sort(key=lambda item: item['path'])
        descriptor = {'kind': ACQUISITION_KIND, 'repository': REPOSITORY, 'revision': REVISION,
                      'path': root, 'files': files, 'selected_articulation': summary}
        types = summary['movable_joint_types']
        facts = {'articulated': bool(types), 'declared_rotational_joint': bool({'revolute', 'continuous'} & set(types)),
                 'declared_translational_joint': 'prismatic' in types, 'declared_mimic_joint': bool(summary['mimic']),
                 'declared_single_joint': summary['movable_joint_count'] == 1}
        license_info = record.license
        if summary.get('object_source_license', 'CC-BY-4.0').casefold() != 'cc-by-4.0':
            license_info = dict(license_info, status='conflicting', object_claim=summary['object_source_license'])
        return replace(
            record, license=license_info,
            capabilities={key: {'value': value, 'evidence': 'declared'} for key, value in facts.items()},
            availability=dict(record.availability, acquisition=descriptor,
                              estimated_download_bytes=sum(item['size'] for item in files), files_complete=True),
            provenance=dict(record.provenance, selected_articulation=summary,
                            selected_tree_sha256=hashlib.sha256(tree).hexdigest()),
        )
