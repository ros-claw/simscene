"""Acquire an exact NeoWorld USDZ and its pinned selected-source attribution."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import tempfile

from ..assets import SearchError
from ..cache import AssetCache
from ..catalog.models import AssetRef, canonical_json
from ..catalog.providers.neoworld import (
    ACQUISITION_KIND, ARTICULATED_PROFILES, ATTRIBUTION_FILES, REPOSITORY, REVISION,
    SIDECAR_MAX_BYTES, SOURCE_ID, object_folder, summarize_sidecars,
)
from ..huggingface_cache import _url
from .locks import cache_lock, copy_acquired_to_job
from .transfer import BudgetExceeded, TransferBudget, current_budget, transfer_scope


def validate_descriptor(descriptor, ref):
    folder = object_folder(ref.asset_id)
    root = f'{folder}/object.usdz'
    if (ref.source_id != SOURCE_ID or ref.revision != REVISION or ref.variant_id is not None
            or descriptor.get('repository') != REPOSITORY or descriptor.get('revision') != REVISION
            or descriptor.get('path') != root or descriptor.get('kind') != ACQUISITION_KIND):
        raise ValueError('NeoWorld selection differs from its pinned release or object path')
    entries = descriptor.get('files')
    sidecars = {f'{folder}/articulation.json', f'{folder}/physics.json'}
    expected = {root, *sidecars, *ATTRIBUTION_FILES}
    if not isinstance(entries, list) or len(entries) != len(expected):
        raise ValueError('NeoWorld requires five pinned selected source files')
    paths = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {'path', 'size', 'sha256'}:
            raise ValueError('invalid NeoWorld selected file')
        path, size, digest = entry['path'], entry['size'], entry['sha256']
        if (not isinstance(path, str) or path not in expected or path in paths or type(size) is not int
                or size <= 0 or not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest)):
            raise ValueError('invalid NeoWorld file identity or duplicate selected path')
        if path in ATTRIBUTION_FILES and (size, digest) != ATTRIBUTION_FILES[path]:
            raise ValueError('NeoWorld attribution differs from its pinned release')
        if path in sidecars and size > SIDECAR_MAX_BYTES:
            raise ValueError('NeoWorld selected sidecar exceeds its bound')
        paths.add(path)
    facts = descriptor.get('selected_articulation')
    if not isinstance(facts, dict) or not isinstance(facts.get('mimic'), list):
        raise ValueError('NeoWorld selected sidecar facts are required')
    return entries


def _check_sidecars(directory, ref, descriptor, profile_id):
    folder = directory/object_folder(ref.asset_id)
    try:
        facts = summarize_sidecars(
            json.loads((folder/'articulation.json').read_text(encoding='utf8')),
            json.loads((folder/'physics.json').read_text(encoding='utf8')),
            ref.asset_id,
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise SearchError('verification_failed: acquired NeoWorld sidecar is invalid') from None
    if facts != descriptor['selected_articulation']:
        raise SearchError('verification_failed: acquired NeoWorld sidecar differs from the frozen facts')
    if facts.get('object_source_license', 'CC-BY-4.0').casefold() != 'cc-by-4.0':
        raise SearchError('license_unresolved: NeoWorld selected source has a conflicting license')
    if facts['mimic'] and profile_id in ARTICULATED_PROFILES:
        raise SearchError('physics_profile_unsupported: selected NeoWorld sidecars declare mimic coupling')


def acquire_neoworld(descriptor, ref, limits, config, source_record, license_info, provenance,
                     profile_id, job_directory=None):
    entries = validate_descriptor(descriptor, ref)
    if (AssetRef.from_dict(source_record.get('ref')) != ref or source_record.get('entry_path') != descriptor['path']
            or (source_record.get('availability') or {}).get('acquisition') != descriptor
            or not isinstance(license_info, dict) or license_info.get('status') != 'known'
            or license_info.get('license') != 'CC-BY-4.0'):
        raise ValueError('NeoWorld descriptor or license differs from the selected record')
    directory = Path(config['asset_cache_directory'])
    capacity = config['asset_cache_capacity_bytes']
    cache = AssetCache(None, directory, capacity)
    budget = current_budget() or TransferBudget(limits['download_bytes'], limits['unpacked_bytes'],
                                                 limits['staging_bytes'])
    root = descriptor['path']
    source = _url(REPOSITORY, REVISION, PurePosixPath(root))
    files = [dict(item, url=_url(REPOSITORY, REVISION, PurePosixPath(item['path']))) for item in entries]
    files.sort(key=lambda item: item['path'])
    manifest = hashlib.sha256(canonical_json(files, exclude_volatile=False).encode()).hexdigest()
    pin = {'schema': 'simscene.neoworld_source.v1', 'descriptor': descriptor, 'license': license_info}
    key = hashlib.sha256(canonical_json(pin, exclude_volatile=False).encode()).hexdigest()
    target = directory/key
    size = sum(item['size'] for item in files)
    try:
        limit = min(capacity, limits['unpacked_bytes'], limits['staging_bytes'], budget.package_limit(capacity))
        if size > limit:
            raise BudgetExceeded('NeoWorld selected source exceeds staging/unpacked budget')
        with cache_lock(directory), transfer_scope(budget):
            if target.exists():
                result = cache._verified_cached(target, key, source)
                if result['files'] != files or result.get('manifest_sha256') != manifest:
                    raise SearchError('verification_failed: cached NeoWorld closure differs from selection')
                _check_sidecars(target, ref, descriptor, profile_id)
            else:
                if size > min(limits['download_bytes'], budget.remaining):
                    raise BudgetExceeded('NeoWorld selected source exceeds download budget')
                with tempfile.TemporaryDirectory(dir=directory, prefix='.neoworld-input-') as temporary:
                    staged = Path(temporary)/'contents'
                    staged.mkdir()
                    for item in files:
                        if item['path'] == root:
                            continue
                        actual = budget.download(item['url'], staged/item['path'], max_bytes=item['size'])
                        if actual != (item['size'], item['sha256']):
                            raise SearchError('verification_failed: selected NeoWorld file content changed')
                    _check_sidecars(staged, ref, descriptor, profile_id)
                    model = next(item for item in files if item['path'] == root)
                    actual = budget.download(model['url'], staged/root, max_bytes=model['size'])
                    if actual != (model['size'], model['sha256']):
                        raise SearchError('verification_failed: selected NeoWorld USDZ content changed')
                    result = {
                        'source': source, 'repository': REPOSITORY, 'revision': REVISION,
                        'package_sha256': key, 'root': str(target/root), 'files': files,
                        'dependency_status': 'resolved_locally', 'unresolved_dependencies': [],
                        'dependency_scope': 'Pinned selected release files are local; preparation checks USDZ member and dependency closure.',
                        'source_ref': ref.to_dict(), 'metadata': source_record, 'license': license_info,
                        'provenance': provenance, 'neoworld_articulation': descriptor['selected_articulation'],
                        'manifest_sha256': manifest, 'source_manifest_hash': manifest,
                    }
                    encoded = json.dumps(result, ensure_ascii=False, indent=2).encode()
                    if size + len(encoded) > limit:
                        raise BudgetExceeded('NeoWorld selected source manifest exceeds staging/unpacked budget')
                    (staged/'simscene-lock.json').write_bytes(encoded)
                    cache._evict(size + len(encoded))
                    staged.rename(target)
                    cache._write_provenance(result)
            if size + (target/'simscene-lock.json').stat().st_size > limit:
                raise BudgetExceeded('cached NeoWorld source exceeds staging/unpacked budget')
        result = dict(result, actual_download_bytes=budget.actual_download_bytes, transfer_ledger=budget.ledger,
                      asset_handle='acquired:sha256:'+key)
        if job_directory is not None:
            result = copy_acquired_to_job(result, directory, Path(job_directory)/'source',
                                          staging_budget_bytes=limits['staging_bytes'])
        return result
    except Exception as error:
        error.actual_download_bytes = budget.actual_download_bytes
        error.transfer_ledger = budget.ledger
        raise
