"""Bounded metric relations on one measured, horizontal support.

Each axis has constraints of the form x[j] >= x[i] + distance, with a fixed
origin at node zero. A conflicting pair of footprints needs one of four
separating inequalities. Branch only on actual overlaps, never on a grid.
"""
import math
import random

from .scene import SceneError


DIRECTIONS = {'left_of': (0, False), 'right_of': (0, True),
              'in_front_of': (1, False), 'behind': (1, True)}
ALIGN = {'align_x': 0, 'align_y': 1}
MAX_NODES = 2048
EPS = 1e-8


def _relation_edges(rules, ids, half, clearance):
    if not isinstance(rules, list) or len(rules) > 32:
        raise SceneError('relations must be a list of at most 32 rules')
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get('type'), str):
            raise SceneError('invalid relation object')
        kind = rule['type']
        fields = {'type', 'a', 'b'}
        if kind == 'near':
            fields.add('max_gap_m')
        if (set(rule) != fields or rule['a'] not in ids or rule['b'] not in ids or rule['a'] == rule['b']):
            raise SceneError('relation requires distinct placement IDs a and b and exact fields')
        a, b = ids.index(rule['a']) + 1, ids.index(rule['b']) + 1
        if kind in DIRECTIONS:
            axis, reverse = DIRECTIONS[kind]
            if reverse:
                a, b = b, a
            yield axis, a, b, half[a][axis] + half[b][axis] + clearance
        elif kind in ALIGN:
            yield ALIGN[kind], a, b, 0.
            yield ALIGN[kind], b, a, 0.
        elif kind == 'near':
            gap = rule['max_gap_m']
            if type(gap) not in (float, int) or not 0 <= gap <= 1000 or not math.isfinite(gap):
                raise SceneError('near relation requires a finite max_gap_m in [0, 1000]')
            for axis in (0, 1):
                distance = half[a][axis] + half[b][axis] + gap
                yield axis, a, b, -distance
                yield axis, b, a, -distance
        else:
            raise SceneError('unknown layout relation: ' + kind[:64])


def _centers(n, edges):
    # Propagate lower and upper bounds from the fixed origin. Both extremal
    # solutions satisfy all inequalities, so their midpoint also satisfies them.
    low = [[0., 0.]] + [[-math.inf, -math.inf] for _ in range(n)]
    high = [[0., 0.]] + [[math.inf, math.inf] for _ in range(n)]
    for _ in range(n + 1):
        changed = False
        for k, i, j, distance in edges:
            if low[j][k] + EPS < low[i][k] + distance:
                low[j][k] = low[i][k] + distance
                changed = True
            if high[i][k] - EPS > high[j][k] - distance:
                high[i][k] = high[j][k] - distance
                changed = True
            if low[j][k] > high[j][k] + EPS or low[i][k] > high[i][k] + EPS:
                return None
        if not changed:
            return [[(a + b) / 2 for a, b in zip(lo, hi)] for lo, hi in zip(low, high)]
    return None  # positive cycle


def _separations(points, half, reserved, clearance):
    for i in range(1, len(points)):
        for j in range(1, i):
            distance = [half[i][k] + half[j][k] + clearance for k in (0, 1)]
            if all(abs(points[i][k] - points[j][k]) + EPS < distance[k] for k in (0, 1)):
                return [(k, a, b, distance[k]) for k in (0, 1) for a, b in ((i, j), (j, i))]
        for rect in reserved:
            lo = [rect['min_xy'][k] - half[i][k] - clearance for k in (0, 1)]
            hi = [rect['max_xy'][k] + half[i][k] + clearance for k in (0, 1)]
            if all(lo[k] + EPS < points[i][k] < hi[k] - EPS for k in (0, 1)):
                return [(k, i, 0, -lo[k]) for k in (0, 1)] + [(k, 0, i, hi[k]) for k in (0, 1)]
    return []


def solve(request):
    ids = [item['id'] for item in request['items']]
    half = [None] + [[d / 2 for d in item['size_m'][:2]] for item in request['items']]
    clearance = request['clearance_m']
    reserved = request['reserved_xy']
    if len(reserved) > 96:
        raise SceneError('relation layout permits at most 96 reserved rectangles')
    lo, hi = request['support']['min_xy'], request['support']['max_xy']
    edges = []
    for i in range(1, len(half)):
        for k in (0, 1):
            edges.append((k, 0, i, lo[k] + clearance + half[i][k]))
            edges.append((k, i, 0, -hi[k] + clearance + half[i][k]))
    edges.extend(_relation_edges(request['relations'], ids, half, clearance))
    rng = random.Random(request['seed'])
    pending = [edges]
    for visited in range(1, MAX_NODES + 1):
        if not pending:
            break
        current = pending.pop()
        points = _centers(len(ids), current)
        if points is None:
            continue
        choices = _separations(points, half, reserved, clearance)
        if not choices:
            rows = [{'id': name, 'offset_xy': [points[i][k] - (lo[k] + hi[k]) / 2 for k in (0, 1)]}
                    for i, name in enumerate(ids, 1)]
            return {'placements': rows, 'backend': {'name': 'simscene_relations', 'version': '1',
                    'frame': 'support_local_xy', 'visited_nodes': visited, 'node_limit': MAX_NODES}}
        rng.shuffle(choices)
        pending.extend(current + [edge] for edge in choices)
    if pending:
        raise SceneError('relation search budget exhausted; feasibility unknown, no partial layout')
    raise SceneError('infeasible layout: check relations, object sizes, clearance and reserved areas')


def check_relations(rules, boxes, clearance):
    """Read back actual post-edit bounds, independently of the proposed offsets."""
    checks = []
    for rule in rules:
        a, b = boxes[rule['a']], boxes[rule['b']]
        kind = rule['type']
        if kind in DIRECTIONS:
            k, reverse = DIRECTIONS[kind]
            if reverse:
                a, b = b, a
            metric = 'edge_gap_m'
            value = b['min'][k] - a['max'][k]
            satisfied = value >= clearance - 1e-7
        elif kind in ALIGN:
            k = ALIGN[kind]
            metric = 'center_error_m'
            value = abs(a['min'][k] + a['max'][k] - b['min'][k] - b['max'][k]) / 2
            satisfied = value <= 1e-7
        else:
            metric = 'max_axis_gap_m'
            value = max(max(0., a['min'][k] - b['max'][k], b['min'][k] - a['max'][k]) for k in (0, 1))
            satisfied = value <= rule['max_gap_m'] + 1e-7
        if not satisfied:
            raise SceneError(f'placement failed measured relation {rule}')
        checks.append({**rule, metric: value, 'satisfied': True})
    return checks
