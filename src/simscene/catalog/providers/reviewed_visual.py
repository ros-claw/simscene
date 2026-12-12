"""Common admission boundary for exact visual-only OpenUSD closures."""
import hashlib
from importlib import resources

import yaml

from ..network import MetadataError


SOURCES = frozenset({'physicl-simready', 'usdcraft-daily'})


def load_pins(name, expected_sha256):
    data = resources.files('simscene.catalog').joinpath('data/' + name).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise MetadataError('bundled visual selection changed: ' + name)
    return yaml.safe_load(data)


def descriptor(repository, revision, folder, root, files):
    return {'kind': 'hf_usd_package', 'repository': repository, 'revision': revision,
            'package_path': folder, 'path': folder + '/' + root, 'files_complete': True,
            'files': [dict(item, path=folder + '/' + item['path']) for item in files]}


def availability(package):
    return {'status': 'inspected', 'granularity': 'dependency_closure',
            'estimated_download_bytes': sum(f['size'] for f in package['files']),
            'files_complete': True, 'acquisition': package}


def check_selection(ref, package, license_info, profile, parameters):
    """Recheck portable and persisted plans independently of the search index."""
    if ref.source_id == 'usdcraft-daily':
        from .usdcraft_daily import selected_package
    elif ref.source_id == 'physicl-simready':
        from .physicl import selected_package
    else:
        raise ValueError('no reviewed visual source')
    expected, license = selected_package(ref)
    if package != expected or license_info != license:
        raise ValueError('visual package or license differs from its pinned selection')
    if (profile != 'visual_prop_v1' or parameters.get('source_physics_policy') != 'replace_visual_only'
            or parameters.get('scale_mode', 'preserve') != 'preserve'):
        raise ValueError('only original-scale visual_prop_v1 with replace_visual_only is supported')
