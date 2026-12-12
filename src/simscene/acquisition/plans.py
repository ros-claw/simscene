"""Immutable selection and preparation plans. Planning starts no converter or physics."""
import fcntl
import hashlib
import json
from pathlib import Path

from ..catalog.providers.reviewed_visual import SOURCES as VISUAL_SOURCES
from ..catalog.config import read as configuration
from ..catalog.models import AssetRef, canonical_json
from ..preparation.profiles import validate_parameters, PROFILE_VERSION, PreparationError
from ..preparation.environment import current_runtime


def payload_hash(value):
    return hashlib.sha256(canonical_json(value, exclude_volatile=False).encode()).hexdigest()


def make_plan(ref, profile_id='visual_prop_v1', parameters=None, target=None, budgets=None,
              *, record=None, runtime=None, config=None):
    from ..catalog.search import resolve_asset
    config = config or configuration()
    ref = AssetRef.from_dict(ref) if isinstance(ref, dict) else ref
    if not isinstance(ref, AssetRef): raise ValueError('asset_ref must be a valid AssetRef')
    ref.validate_selection()
    record = record or resolve_asset(ref, index_directory=config['index_directory'], registry_path=config.get('registry_path'))
    if record.ref != ref: raise ValueError('resolved selection does not match ref')
    budgets = dict(budgets or {})
    allowed = {'download_bytes', 'unpacked_bytes', 'staging_bytes'}
    if set(budgets)-allowed: raise ValueError('unknown acquisition budget')
    for k, default in [('download_bytes', config['asset_download_bytes']),
                       ('unpacked_bytes', config['unpacked_bytes']), ('staging_bytes', config['staging_bytes'])]:
        budgets.setdefault(k, default)
        if type(budgets[k]) is not int or budgets[k] <= 0: raise ValueError('positive integer required: '+k)
    blocking = []; normalized = None
    availability = record.availability or {}
    metadata_only = (ref.source_id in VISUAL_SOURCES and availability.get('status') == 'metadata_only'
                     and not availability.get('acquisition'))
    if not metadata_only:
        try:
            normalized = validate_parameters(profile_id, parameters or {})
        except PreparationError as error:
            blocking.append({'code': error.code, 'detail': str(error)})
    try:
        if metadata_only:
            runtime = None
        elif ref.source_id in VISUAL_SOURCES:
            from ..preparation.environment import visual_runtime
            runtime = visual_runtime()
        else:
            runtime = runtime or current_runtime(config=config)
    except ValueError as error:
        code, _, detail = str(error).partition(':')
        code=getattr(error,'code',None) or (code if detail else 'environment_probe_required')
        blocking.append({'code':code,'detail':detail.strip() or str(error)}); runtime = None
    if runtime and target is not None and target != runtime['target']:
        blocking.append({'code':'plan_environment_changed','detail':'requested target differs from observed runtime'})
    license_info = record.license or {'status':'unknown','license':None}
    if license_info.get('status') in ('unknown', 'conflicting'):
        blocking.append({'code':'license_unresolved','detail':'asset license requires source-specific review'})
    elif license_info.get('status')=='restricted':
        blocking.append({'code':'license_restricted','detail':'restricted assets require a source-specific audited usage policy; no blanket grant inferred'})
    if availability.get('gated') or availability.get('private'):
        blocking.append({'code':'source_gated','detail':'no automatic gated/private acquisition'})
    descriptor = availability.get('acquisition') or {}
    if ref.source_id in VISUAL_SOURCES and not metadata_only:
        from ..catalog.providers.reviewed_visual import check_selection
        try:
            check_selection(ref, descriptor, license_info, profile_id, normalized or {})
            if availability.get('estimated_download_bytes') != sum(f['size'] for f in descriptor['files']):
                raise ValueError('download estimate differs from the pinned file sizes')
        except ValueError as error:
            blocking.append({'code': 'physics_profile_unsupported' if profile_id != 'visual_prop_v1'
                             else 'verification_failed', 'detail': str(error)})
    unpacked_estimate = None
    source_costs = {}
    if descriptor.get('kind') in {'hf_single_glb','hf_usd_package','hf_neoworld_usdz'} or ref.source_id == 'abo-glb':
        ref.validate_selection(huggingface=True)
        from ..catalog.registry import load_registry
        source = load_registry(config.get('registry_path')).get(ref.source_id)
        if ref.source_id == 'abo-glb' and not descriptor:
            descriptor={'kind':'hf_single_glb','repository':source.repository,'revision':ref.revision,'path':record.entry_path}
        if source.state not in {'audited','enabled'}:
            blocking.append({'code':'source_unavailable','detail':'source has not passed static adapter admission'})
        if descriptor.get('repository') != source.repository or descriptor.get('revision') != ref.revision or descriptor.get('path') != record.entry_path:
            blocking.append({'code':'verification_failed','detail':'acquisition descriptor differs from source selection'})
        if descriptor.get('kind') == 'hf_single_glb':
            descriptor = dict(descriptor,additional_paths=descriptor.get('additional_paths',['LICENSE-CC-BY-4.0.txt']))
        if descriptor.get('kind')=='hf_usd_package' and not descriptor.get('files'):
            blocking.append({'code':'dependency_missing','detail':'native package requires a selected file content pin'})
        if descriptor.get('kind') == 'hf_neoworld_usdz':
            from .neoworld import validate_descriptor
            from ..catalog.providers.neoworld import ARTICULATED_PROFILES
            try:
                validate_descriptor(descriptor, ref)
            except ValueError as error:
                blocking.append({'code': 'verification_failed', 'detail': str(error)})
            if source.adapter != 'neoworld':
                blocking.append({'code': 'source_unavailable', 'detail': 'NeoWorld source is not admitted'})
            facts = descriptor.get('selected_articulation') or {}
            if isinstance(facts, dict) and facts.get('mimic') and profile_id in ARTICULATED_PROFILES:
                blocking.append({'code': 'physics_profile_unsupported',
                                 'detail': ('NeoWorld selected sidecars declare mimic coupling. This articulated '
                                            'profile does not preserve it. Use visual-only scope or inspect the '
                                            'independent-joint microwave candidate kit_microwave_oven-c6ad157260--00002.')})
    if descriptor.get('kind') in {'hf_glb','hf_single_glb'} or ref.source_id == 'abo-glb':
        if runtime and not runtime.get('predecoder_configuration'):
            blocking.append({'code':'unsupported_codec','detail':'standard GLB preparation requires the verified meshopt predecoder; run asset probe after toolchain setup'})
        if ref.source_id == 'abo-glb':
            descriptor = {'kind':'hf_glb','repository':source.repository,'revision':ref.revision,'path':record.entry_path}
    elif ref.source_id == 'nvidia-usd-search':
        descriptor = {'kind':'usd_dependency_closure','asset_url':
                      availability.get('asset_url') or (record.provenance or {}).get('asset_url')}
    elif ref.source_id in {'local-sand3d', 'local-usdcraft-sdk'} and descriptor.get('kind') == 'generated_package':
        if descriptor.get('revision') != ref.revision:
            blocking.append({'code':'verification_failed','detail':'generated content revision differs from selection'})
    elif descriptor.get('kind') == 'http_files':
        if ref.source_id != 'polyhaven' or descriptor.get('source')!='polyhaven':
            blocking.append({'code':'source_unavailable','detail':'HTTP source has no reviewed acquisition adapter'})
        if profile_id!='environment_v1' or descriptor.get('asset_type')!='hdri':
            blocking.append({'code':'physics_profile_unsupported','detail':'selected HTTP files currently prepare only HDRI environment_v1; material maps have no geometry/physics role'})
    elif descriptor.get('kind') == 'hf_molmo_archive':
        from ..catalog.registry import load_registry
        from .molmo import estimate_source_sizes, supports_preparation, validate_descriptor
        source = load_registry(config.get('registry_path')).get(ref.source_id)
        if source.adapter != 'molmo' or source.state not in {'audited', 'enabled'}:
            blocking.append({'code': 'source_unavailable', 'detail': 'MolmoSpaces THOR is not admitted'})
        try:
            selected = validate_descriptor(descriptor, ref)
            cache_bytes, unpacked_estimate, cold_staging = estimate_source_sizes(selected, config['asset_cache_directory'])
            source_costs = {'estimated_source_cache_bytes': cache_bytes,
                            'estimated_cold_staging_bytes': cold_staging,
                            'warm_source_cache_required': cold_staging > budgets['staging_bytes']}
            if unpacked_estimate > budgets['unpacked_bytes']:
                blocking.append({'code': 'budget_exceeded', 'detail': 'known expanded MolmoSpaces archive exceeds unpacked budget'})
            if cache_bytes > min(budgets['staging_bytes'], config['asset_cache_capacity_bytes']):
                blocking.append({'code': 'budget_exceeded', 'detail': 'selected MolmoSpaces closure exceeds cache capacity or minimum staging budget'})
        except ValueError as error:
            blocking.append({'code': 'verification_failed', 'detail': str(error)})
        if not supports_preparation(ref.asset_id, profile_id, normalized or {}):
            blocking.append({'code': 'physics_profile_unsupported',
                             'detail': 'MolmoSpaces THOR admits visual roles and a measured Side_Table_313_1 tabletop proxy.'})
    elif metadata_only:
        blocking.append({'code': 'source_unavailable',
                         'detail': 'Metadata only. Filter for reviewed_visual_prop to find preparable selections.'})
    elif availability.get('status') == 'metadata_only':
        blocking.append({'code': 'source_unavailable',
                         'detail': 'Catalog metadata only. A bounded single-asset download is unavailable.'})
    elif descriptor.get('kind') not in {'hf_usd_package', 'hf_neoworld_usdz'}:
        blocking.append({'code':'source_unavailable','detail':'source has no M1 acquisition adapter'})
    estimate = availability.get('estimated_download_bytes')
    if estimate is not None and (type(estimate) is not int or estimate < 0):
        raise ValueError('invalid source download estimate')
    if estimate is not None and estimate > budgets['download_bytes']:
        blocking.append({'code':'budget_exceeded','detail':'known selected file size exceeds transfer budget'})
    payload = {'schema_version':1, 'asset_ref':ref.to_dict(), 'source_snapshot':record.to_dict(),
        'profile_id':profile_id, 'profile_version':PROFILE_VERSION,
        'parameters':normalized if normalized is not None else parameters or {},
        'target':runtime['target'] if runtime else target,
        'toolchain_requirements':runtime['installation'] if runtime else None,
        'converter_selection':runtime['converter'] if runtime else None,
        'converter_environment':runtime.get('predecoder_configuration') if runtime else None,
        'budget_breakdown':budgets,'acquisition':descriptor,'files':[], 'files_complete':False,
        'granularity':availability.get('granularity'), 'estimated_download_bytes':estimate,
        'estimated_unpacked_bytes':unpacked_estimate, 'unknown_sizes':unpacked_estimate is None,'runtime_dependencies':[],
        'content_identity':'pending_acquisition_content_lock', 'license_decision':license_info,
        'ready_to_fetch':not blocking,'blocking_reasons':blocking}
    if ref.source_id in VISUAL_SOURCES and not blocking:
        payload.update(files=descriptor['files'], files_complete=True)
    payload.update(source_costs)
    digest = payload_hash(payload); result = dict(payload, plan_id=digest, plan_payload_sha256=digest)
    folder = Path(config['home'])/'asset-plans'; folder.mkdir(parents=True, exist_ok=True)
    with (folder/'.plans.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX); path = folder/(digest+'.json')
        encoded = json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)+'\n'
        if path.exists():
            if json.loads(path.read_text()) != result: raise ValueError('plan identity collision or modified plan')
        else:
            with path.open('x') as f: f.write(encoded)
    return dict(json.loads(encoded), plan_ref=str(path))


def load_plan(plan_id, *, config=None):
    import re
    if not isinstance(plan_id,str) or not re.fullmatch('[0-9a-f]{64}',plan_id):
        raise ValueError('invalid plan_id')
    config = config or configuration(); path = Path(config['home'])/'asset-plans'/(plan_id+'.json')
    plan = json.loads(path.read_text()); payload = dict(plan)
    digest = payload.pop('plan_payload_sha256'); payload.pop('plan_id')
    if digest != plan_id or payload_hash(payload) != digest:
        raise ValueError('verification_failed: immutable plan changed')
    return plan
