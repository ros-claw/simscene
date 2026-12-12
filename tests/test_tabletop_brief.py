import pytest

from simscene.catalog.tabletop import plan_tabletop


def test_bilingual_selection_is_deterministic_and_pinned():
    zh = plan_tabletop('把面包放在梨左边，喝咖啡的杯子在梨后方，装麦片的碗在杯子左边，右边留空')
    en = plan_tabletop('pastry left of pear, mug behind pear, cereal bowl left of mug, leave right clear')
    assert zh == en
    assert zh['status'] == 'planned' and zh['model_bytes'] == 0 and not zh['physics_tested']
    assert [r['id'] for r in zh['items']] == ['pastry', 'pear', 'mug', 'bowl']
    assert all(len(r['ref']['revision']) == 40 and r['preview'] for r in zh['items'])
    assert len(zh['layout']['relations']) == 3 and zh['right_strip_m'] == .06
    assert zh['estimated_download_bytes'] == 12028510
    assert len(zh['proposed_offsets']) == 4


def test_category_falls_back_to_fitting_alternative_and_honors_sources():
    assert plan_tabletop('水果')['items'][0]['id'] == 'pear'
    assert plan_tabletop('fruit', width_m=.11)['items'][0]['id'] == 'peach'
    assert plan_tabletop('snack', source_ids=['physicl-simready'])['items'][0]['id'] == 'pastry'
    assert plan_tabletop('mug', source_ids=['usdcraft-daily'])['status'] == 'no_source'
    assert plan_tabletop('瑜伽砖', width_m=.15)['status'] == 'infeasible'
    assert plan_tabletop('面包，梨', budget_bytes=9000000)['status'] == 'over_budget'
    assert plan_tabletop('梨在杯子左边，杯子在梨左边')['status'] == 'infeasible'


@pytest.mark.parametrize('brief', ['宠物碗', 'not a mug', 'pear on mug', '杯子在梨里面',
                                    '梨，未知物', '梨，梨', '碗在碗后面', ''])
def test_no_silent_partial_or_ambiguous_requests(brief):
    with pytest.raises(ValueError):
        plan_tabletop(brief)


@pytest.mark.parametrize('options', [dict(width_m=True), dict(clearance_m=-1), dict(depth_m=float('nan')),
                                    dict(budget_bytes=False), dict(source_ids=[]), dict(source_ids=['bogus'])])
def test_invalid_constraints(options):
    with pytest.raises(ValueError):
        plan_tabletop('pear', **options)


def test_recorded_briefs_reproduce_the_same_choices_and_geometry():
    import hashlib
    import json
    from pathlib import Path
    from simscene.layout_relations import check_relations

    root = Path(__file__).resolve().parents[1]
    evidence = json.loads((root/'docs/validation/tabletop-experiments.json').read_text())
    for i, run in enumerate(evidence['visual'], 1):
        width, depth = run['board_xy_m']
        plan = plan_tabletop(run['brief'], width, depth)
        assert plan['rejected'] == run['rejected']
        assert plan['estimated_download_bytes'] == run['selected_bytes']
        assert [item['ref'] for item in plan['items']] == [row['ref'] for row in run['items']]
        boxes = {k: dict(min=lo, max=hi) for k, (lo, hi) in run['bounds_m'].items()}
        layout = plan['layout']
        assert check_relations(layout['relations'], boxes, layout['clearance_m']) == run['relation_checks']
        preview = root/f'docs/media/tabletop-brief-{i}.jpg'
        assert hashlib.sha256(preview.read_bytes()).hexdigest() == run['preview_sha256']
