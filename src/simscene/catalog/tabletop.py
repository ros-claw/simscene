"""Small, offline bilingual grammar over reviewed visual packages.

Unknown clauses fail closed. The asset planner revalidates any chosen
reference and the scene planner measures real prepared geometry again.
"""
import itertools
import math
import re

from ..layout_relations import solve
from ..scene import SceneError
from . import config
from .models import AssetRef
from .providers import physicl, usdcraft_daily as daily
from .providers.reviewed_visual import SOURCES, load_pins
from .registry import load_registry


# Names are the stable scene roles shared by the example and texture checks.
ROLES = {
    'pear': ('ds2_V0513_04', '梨', '梨子'),
    'peach': ('ds2_V0499_01', '桃子', '桃'),
    'tomato': ('ds2_V0500_03', '番茄', '西红柿'),
    'muffin': ('ds2_V0472_04', '玛芬', '松饼'),
    'block': ('ds2_V0412_01', '瑜伽砖', 'yoga block'),
    'mug': ('coffee_mug_0986239d', '咖啡杯', '杯子', '喝咖啡的杯子', 'coffee mug', 'cup'),
    'bowl': ('cereal_bowl_5fcfcc3e', '饭碗', '麦片碗', '碗', '装麦片的碗', 'cereal bowl'),
    'pastry': ('breakfast_pastry_62f04f0b', '点心', '面包', 'pretzel', 'bread'),
}
CATEGORIES = {'fruit': ('pear', 'peach'), 'snack': ('muffin', 'pastry')}
TERMS = {word: role for role, (_, *words) in ROLES.items() for word in (role, *words)}
TERMS.update({'水果': 'fruit', 'fruit': 'fruit', '零食': 'snack', 'snack': 'snack'})
DIRECTIONS = {'左': 'left_of', '右': 'right_of', '前': 'in_front_of', '后': 'behind',
              'left of': 'left_of', 'right of': 'right_of', 'in front of': 'in_front_of', 'behind': 'behind'}


def _parse(brief):
    if not isinstance(brief, str) or not 1 <= len(brief) <= 512:
        raise ValueError('expected a tabletop brief of 1..512 characters')
    roles, relations, strip = [], [], False
    clauses = re.split('[,，、。;；]', brief.lower().strip().rstrip('。.'))
    if len(clauses) > 16:
        raise ValueError('at most 16 tabletop clauses')
    for raw in clauses:
        clause = ' '.join(raw.split())
        if clause in ('右边留空', '右侧留空', 'leave right clear'):
            strip = True
            continue
        if clause in TERMS:
            if TERMS[clause] in roles:
                raise ValueError('duplicate role, use each item once or refer to it in relations')
            roles.append(TERMS[clause])
            continue
        zh = re.fullmatch(r'把?(.+?)(?:放)?在(.+?)的?([左右前后])[边方侧面]?', clause)
        en = re.fullmatch(r'(.+?) (left of|right of|in front of|behind) (.+)', clause)
        if zh:
            a, b, direction = zh.groups()
        elif en:
            a, direction, b = en.groups()
        else:
            raise ValueError('unknown tabletop clause: ' + clause[:64])
        if a not in TERMS or b not in TERMS or TERMS[a] == TERMS[b]:
            raise ValueError('expected two distinct known roles: ' + clause[:64])
        a, b = TERMS[a], TERMS[b]
        roles.extend(role for role in (a, b) if role not in roles)
        relations.append(dict(a=a, b=b, type=DIRECTIONS[direction]))
    if not 1 <= len(roles) <= 8:
        raise ValueError('expected 1..8 distinct tabletop roles')
    return roles, relations, .06 if strip else 0.


def _catalog(source_ids):
    if source_ids is not None and (not isinstance(source_ids, list) or not 1 <= len(source_ids) <= 2
                                   or any(not isinstance(x, str) or x not in SOURCES for x in source_ids)):
        raise ValueError('select usdcraft-daily and/or physicl-simready')
    registry = load_registry(config.read().get('registry_path'))
    admitted = {s.source_id for s in registry.sources
                if s.source_id in (source_ids or SOURCES) and s.state in ('enabled', 'audited')}
    pins = {**daily._pins(), **load_pins('physicl.yaml', physicl.PINS_SHA)}
    items = {}
    for name, (key, query, *_) in ROLES.items():
        source = physicl if key in physicl.NAMES else daily
        if source.SOURCE_ID not in admitted:
            continue
        pin = pins[key]
        ref = AssetRef(source.SOURCE_ID, key, source.REVISION)
        items[name] = dict(id=name, ref=ref.to_dict(), query=query, size_m=pin['dimensions_m'],
                           estimated_download_bytes=sum(row['size'] for row in pin['files']),
                           preview='src/simscene/catalog/data/tabletop/' + name + '.jpg',
                           preview_uri='simscene://catalog/tabletop/' + name)
    return items


def plan_tabletop(brief, width_m=.50, depth_m=.38, clearance_m=.018,
                  budget_bytes=16_000_000, source_ids=None):
    """Return the cheapest complete feasible selection among these eight props."""
    for value in (width_m, depth_m, clearance_m):
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 10:
            raise ValueError('tabletop lengths must be finite metres in [0, 10]')
    if clearance_m > .5:
        raise ValueError('layout clearance is limited to 0.5 m')
    if not width_m or not depth_m or type(budget_bytes) is not int or budget_bytes < 0:
        raise ValueError('provide positive support dimensions and a nonnegative integer byte budget')
    roles, rules, strip = _parse(brief)
    items = _catalog(source_ids)
    options = [[key for key in CATEGORIES.get(role, (role,)) if key in items] for role in roles]
    report = dict(schema='simscene.tabletop_brief.v1', model_bytes=0, physics_tested=False,
                  profile_id='visual_prop_v1', board_xy_m=[width_m, depth_m], right_strip_m=strip,
                  budget_bytes=budget_bytes, scope='Offline visual selection. Recheck prepared bounds before placement.')
    missing = [role for role, choices in zip(roles, options) if not choices]
    if missing:
        return dict(report, status='no_source', missing_roles=missing)
    x, y = width_m / 2, depth_m / 2
    reserved = [dict(min_xy=[x-strip, -y], max_xy=[x, y])] if strip else []
    rejected = []
    candidates = sorted((sum(items[key]['estimated_download_bytes'] for key in keys), keys)
                        for keys in itertools.product(*options) if len(set(keys)) == len(keys))
    for cost, keys in candidates:
        if cost > budget_bytes:
            rejected.append(dict(ids=list(keys), reason='over_budget', bytes=cost))
            continue
        names = dict(zip(roles, keys))
        relations = [dict(rule, a=names[rule['a']], b=names[rule['b']]) for rule in rules]
        selected = [dict(items[key], matched_role=role) for role, key in names.items()]
        try:
            proposal = solve(dict(items=selected, support=dict(min_xy=[-x, -y], max_xy=[x, y]),
                                  clearance_m=clearance_m, relations=relations, seed=42, reserved_xy=reserved))
        except SceneError as exc:
            if not str(exc).startswith('infeasible layout'):
                raise
            rejected.append(dict(ids=list(keys), reason='infeasible', bytes=cost))
            continue
        layout = dict(support='board', relations=relations, clearance_m=clearance_m, seed=42,
                      keepout_bounds=[dict(min=[x-strip, -y, 0], max=[x, y, 2])] if strip else [])
        return dict(report, status='planned', items=selected, estimated_download_bytes=cost, layout=layout,
                    proposed_offsets=proposal['placements'], rejected=rejected)
    reason = 'over_budget' if candidates and candidates[0][0] > budget_bytes else 'infeasible'
    return dict(report, status=reason, rejected=rejected)
