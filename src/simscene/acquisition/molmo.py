"""Verify one range-addressed THOR archive and stage only the selected USDA closure."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
import tempfile

from ..assets import SearchError
from ..cache import AssetCache, _sha256
from ..catalog.models import canonical_json
from ..catalog.providers import molmo
from .locks import cache_lock, copy_acquired_to_job
from .transfer import BudgetExceeded, TransferBudget, current_budget


def validate_descriptor(descriptor, ref):
    record = molmo.selected_record(ref, (molmo.asset_record(row) for row in molmo.load_projection()))
    if descriptor != record.availability['acquisition']:
        raise ValueError('MolmoSpaces THOR acquisition differs from its pinned selected archive and files')
    return record


def _write_tar(zstd, compressed, unpacked, expected_bytes):
    with subprocess.Popen([zstd, '-dcq', '-M64MB', '--', str(compressed)], stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process, unpacked.open('xb') as out:
        count = 0
        try:
            while count <= expected_bytes:
                block = process.stdout.read(min(1024**2, expected_bytes-count+1))
                if not block:
                    break
                count += len(block)
                if count > expected_bytes:
                    raise SearchError('verification_failed: MolmoSpaces archive inflated beyond its pin')
                out.write(block)
            if process.wait() or count != expected_bytes:
                raise SearchError('verification_failed: MolmoSpaces zstd data differs from its inflated size')
        finally:
            if process.poll() is None:
                process.kill()


def _stage_selected(unpacked, staging, expected):
    seen, copied = set(), set()
    try:
        with tarfile.open(unpacked, mode='r:') as archive:
            for member in archive:
                name = member.name
                path = PurePosixPath(name)
                if (not name or path.is_absolute() or path.as_posix() != name or '..' in path.parts
                        or '\\' in name or name in seen or len(seen) >= 4096
                        or (not member.isfile() and not member.isdir()) or member.issparse()):
                    raise SearchError('verification_failed: unexpected MolmoSpaces TAR member')
                seen.add(name)
                if name not in expected:
                    continue
                pin = expected[name]
                if not member.isfile() or member.size != pin['size']:
                    raise SearchError('verification_failed: selected MolmoSpaces file size differs')
                destination = staging/path
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as source, destination.open('xb') as out:
                    shutil.copyfileobj(source, out, length=1024**2)
                if destination.stat().st_size != pin['size'] or _sha256(destination) != pin['sha256']:
                    raise SearchError('verification_failed: selected MolmoSpaces file hash differs')
                copied.add(name)
    except (tarfile.TarError, EOFError):
        raise SearchError('verification_failed: selected MolmoSpaces archive is invalid') from None
    if copied != expected.keys():
        raise SearchError('dependency_missing: selected MolmoSpaces archive omitted a pinned file')


def _attribution(record, archive):
    notice = (
        '# MolmoSpaces THOR attribution\n\n'
        f'{record.title} (`{record.ref.asset_id}`) by the Allen Institute for AI (Ai2).\n'
        f'License: Creative Commons Attribution 4.0 International ({molmo.LICENSE_URL}).\n\n'
        f'Dataset and notices: {molmo.CARD_URL}\n'
        f'THOR asset attribution: {molmo.LICENSE_DECLARATION}\n'
        f'Source archive: `{archive["name"]}` at revision `{molmo.REVISION}`.\n'
        'SimScene extracted the selected default USDA and its local textures without modifying their bytes.\n'
    )
    return notice.encode('utf-8')


def _source_lock(record, directory):
    descriptor = record.availability['acquisition']
    archive = descriptor['archive']
    notice = _attribution(record, archive)
    files = [dict(item, url=molmo.SHARD_URL) for item in descriptor['files']]
    files.append({'path': 'ATTRIBUTION.md', 'size': len(notice), 'sha256': hashlib.sha256(notice).hexdigest(),
                  'url': molmo.CARD_URL})
    files.sort(key=lambda item: item['path'])
    manifest = hashlib.sha256(canonical_json(files, exclude_volatile=False).encode()).hexdigest()
    key = hashlib.sha256(canonical_json({'schema': 'simscene.molmo_thor_source.v1', 'descriptor': descriptor,
                                        'license': record.license, 'manifest_sha256': manifest},
                                       exclude_volatile=False).encode()).hexdigest()
    start = archive['offset']
    byte_range = (start, start+archive['size']-1, molmo.SHARD_BYTES)
    lock = {
        'source': molmo.SHARD_URL, 'repository': molmo.REPOSITORY, 'revision': molmo.REVISION,
        'package_sha256': key, 'root': str(directory/key/descriptor['path']), 'files': files,
        'dependency_status': 'resolved_locally', 'unresolved_dependencies': [], 'runtime_provided_dependencies': {},
        'dependency_scope': 'Curated default USDA plus its exact inspected relative texture files.',
        'source_ref': record.ref.to_dict(), 'metadata': record.to_dict(), 'license': record.license,
        'provenance': record.provenance,
        'manifest_sha256': manifest, 'source_manifest_hash': manifest,
        'molmo_archive': dict(archive, shard_path=molmo.SHARD_PATH, shard_bytes=molmo.SHARD_BYTES,
                              shard_xet_hash=molmo.SHARD_XET, content_range=f'bytes {byte_range[0]}-{byte_range[1]}/{byte_range[2]}'),
    }
    return lock, notice, byte_range


def _source_sizes(lock, encoded):
    """Compute the published closure and its cold temporary disk usage."""
    archive = lock['molmo_archive']
    final_size = len(encoded) + sum(item['size'] for item in lock['files'])
    return final_size, max(archive['inflated_size'], final_size), archive['size'] + archive['inflated_size'] + final_size


def estimate_source_sizes(record, asset_cache_directory):
    directory = Path(asset_cache_directory).expanduser().resolve()
    lock, _, _ = _source_lock(record, directory)
    return _source_sizes(lock, json.dumps(lock, ensure_ascii=False, indent=2).encode())



_TABLETOP_GEOMETRY = {
    'static_proxy': {
        'size_m': [.34, .28, .02],
        'position_m': [0., -.1, .14116],
        'orientation_wxyz': [1., 0., 0., 0.],
    },
    'support_surfaces': {
        'top': {'min_xy': [-.15, -.23], 'max_xy': [.15, .03], 'z_m': .15116},
    },
    'proxy_tolerance_m': .003,
}


def supports_preparation(asset_id, profile_id, parameters):
    """Admit visual roles and the selected measured tabletop proxy."""
    if parameters.get('source_physics_policy') != 'replace_visual_only':
        return False
    return (profile_id == 'visual_prop_v1' or
            (asset_id == 'Side_Table_313_1' and profile_id == 'static_fixture_v1'
             and parameters.get('collision_method') == 'box_proxy'
             and parameters.get('scale_mode', 'preserve') == 'preserve'
             and all(parameters.get(key) == value for key, value in _TABLETOP_GEOMETRY.items())))

def acquire_molmo(descriptor, ref, limits, config, source_record, license_info, provenance,
                  profile_id, parameters, job_directory=None):
    record = validate_descriptor(descriptor, ref)
    if source_record != record.to_dict() or license_info != record.license or provenance != record.provenance:
        raise ValueError('MolmoSpaces THOR record or license differs from its curated source')
    if not supports_preparation(ref.asset_id, profile_id, parameters):
        raise ValueError('physics_profile_unsupported: MolmoSpaces THOR admits visual roles and a measured Side_Table_313_1 tabletop proxy')
    budget = current_budget() or TransferBudget(limits['download_bytes'], limits['unpacked_bytes'], limits['staging_bytes'])
    directory = Path(config['asset_cache_directory']).expanduser().resolve()
    capacity = config['asset_cache_capacity_bytes']
    cache = AssetCache(None, directory, capacity)
    archive = descriptor['archive']
    compressed_size, inflated_size = archive['size'], archive['inflated_size']
    expected = {item['path']: item for item in descriptor['files']}
    result, notice, byte_range = _source_lock(record, directory)
    key = result['package_sha256']
    target = directory/key
    encoded = json.dumps(result, ensure_ascii=False, indent=2).encode()
    final_size, unpacked_size, cold_staging_size = _source_sizes(result, encoded)
    try:
        unpack_limit = min(limits['unpacked_bytes'], budget.unpacked_limit)
        staging_limit = min(limits['staging_bytes'], budget.staging_limit)
        if unpacked_size > unpack_limit or final_size > min(capacity, staging_limit):
            raise BudgetExceeded('MolmoSpaces selected archive exceeds unpacked/cache/staging budget')
        with cache_lock(directory):
            if target.exists():
                cache._verified_cached(target, key, molmo.SHARD_URL, expected_lock_bytes=encoded)
            else:
                if compressed_size > min(limits['download_bytes'], budget.remaining):
                    raise BudgetExceeded('MolmoSpaces selected archive exceeds download budget')
                if cold_staging_size > staging_limit:
                    raise BudgetExceeded('MolmoSpaces selected archive exceeds peak staging budget')
                zstd = shutil.which('zstd')
                if zstd is None:
                    raise SearchError('unsupported_codec: MolmoSpaces THOR acquisition requires zstd')
                with tempfile.TemporaryDirectory(dir=directory, prefix='.molmo-input-') as temporary:
                    work = Path(temporary)
                    compressed, unpacked, staging = work/'archive.tar.zst', work/'archive.tar', work/'contents'
                    staging.mkdir()
                    actual = budget.download(molmo.SHARD_URL, compressed, max_bytes=compressed_size,
                                             expected_content_range=byte_range)
                    if actual != (compressed_size, archive['sha256']):
                        raise SearchError('verification_failed: selected MolmoSpaces archive hash differs')
                    _write_tar(zstd, compressed, unpacked, inflated_size)
                    _stage_selected(unpacked, staging, expected)
                    (staging/'ATTRIBUTION.md').write_bytes(notice)
                    (staging/'simscene-lock.json').write_bytes(encoded)
                    cache._evict(final_size)
                    staging.rename(target)
                    cache._write_provenance(result)
        result = dict(result, actual_download_bytes=budget.actual_download_bytes, transfer_ledger=budget.ledger,
                      asset_handle='acquired:sha256:'+key)
        if job_directory is not None:
            result = copy_acquired_to_job(result, directory, Path(job_directory)/'source', staging_budget_bytes=staging_limit,
                                          expected_cache_lock_bytes=encoded)
        return result
    except Exception as error:
        error.actual_download_bytes = budget.actual_download_bytes
        error.transfer_ledger = budget.ledger
        raise
