#!/usr/bin/env python3
"""Test reusable field validation, rating branches and fixed empty-direction copy."""
import argparse
import importlib.util
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fields', required=True, help='TEMPLATE_FIELDS JSON to test')
    parser.add_argument('--output', help='Optional test result JSON')
    args = parser.parse_args()
    script = Path(__file__).resolve().parent / 'render_marketing_template.py'
    spec = importlib.util.spec_from_file_location('marketing_template', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    fields = json.loads(Path(args.fields).read_text(encoding='utf-8'))
    base = module.render(fields)
    assert all(title in base for title in ['结论', '财务分析概览', '财务风险概览', '财务科目核查清单', '拜访三步', '问题清单'])
    assert base.index('id="decision-conclusion"') < base.index('id="financial-overview"') < base.index('id="risk-overview"') < base.index('id="materials-section"') < base.index('id="visit-assistant"')
    assert not fields.get('lamps')
    assert '可推进立项' in module.render(dict(fields, rating='A'))
    assert 'C｜暂缓' in module.render(dict(fields, rating='C'))
    assert 'D｜信息不足' in module.render(dict(fields, rating='D'))
    assert '现有资料不足' in module.render(dict(fields, rating='D'))
    assert 'D｜信息不足' in module.render(dict(fields, rating='unknown'))
    empty = module.render(dict(fields, directions=[]))
    assert empty.count('暂未识别明确需求信号，首访以结算和现金管理切入') == 1
    unknown = module.render(dict(fields, visitSteps={}))
    assert unknown.count(module.UNKNOWN) >= 3
    scans = fields.get('fraudScans', {})
    module.validate_scans(scans)
    assert sum(len(scans[c]['scans']) for c in ['revenue', 'profit', 'debt']) == 16
    assert any(x['status'] == 'unknown' for c in scans.values() for x in c['scans'])
    assert any(x['status'] == 'attention' for c in scans.values() for x in c['scans'])
    risks = fields.get('risks', [])
    assert len({r['id'] for r in risks}) == len(risks)
    assert all(r['dimension'] in module.DIMENSION_NAMES for r in risks)
    dimensions = module.validate_financial_analysis(fields)
    analysis_html = module.render_financial_analysis(fields)
    assert [x['id'] for x in dimensions] == ['solvency', 'profitability', 'operations', 'cashflow']
    assert all(x in analysis_html for x in ['偿债能力', '短期偿债', '长期偿债', '盈利能力', '营运能力', '现金流状况'])
    assert '<h3>四维分析</h3>' not in analysis_html
    assert analysis_html.count('class="financial-dimension-card"') == analysis_html.count('class="financial-dimension-card" id=')
    assert all(f'id="financial-{dimension["id"]}" open' in analysis_html for dimension in dimensions)
    assert analysis_html.index('financial-solvency') < analysis_html.index('financial-profitability') < analysis_html.index('financial-operations') < analysis_html.index('financial-cashflow')
    assert not any(x in analysis_html for x in ['statements-area', '原始三表', '查看原始科目', 'data-statement'])
    for card in module.re.finditer(r'<details class="material-task-card.*?</details>', base, module.re.S):
        assert card.group(0).count('<dt>') == 3
        assert all(f'<dt>{label}</dt>' in card.group(0) for label in ['用途', '需要补充', '获取对象'])
        assert not any(label in card.group(0) for label in ['获取渠道', '已有依据', '什么时候要', '找谁要', '需要补充的细节', 'material-priority-badge', 'coverage-badge'])
    assert not any(label in base for label in ['risk-light', '>黄</span>', '>灰</span>', 'material-priority-badge'])
    assert base.count('class="layer-icon-wrap"') == 4 and 'class="layer-index"' not in base
    assert base.count('<svg class="layer-icon"') == 4 and '{LAYER_ICONS' not in base
    for dimension in dimensions:
        row_groups = dimension.get('sections', []) if dimension['id'] == 'solvency' else [dimension]
        for group in row_groups:
            for row in group.get('rows', []):
                assert not (row['name'] == '流动比率' and row.get('display', 'percent') == 'percent'), '流动比率不得以百分比显示'
    materials = module.validate_material_catalog(fields)
    assert len({x['id'] for x in materials}) == len(materials)
    assert any(x['coverage'] == 'covered' for x in materials) and any(x['coverage'] == 'missing' for x in materials)
    result = {'status': 'passed', 'ratings': ['A', 'B', 'C', 'D'], 'materials': len(materials), 'risk_count': len(risks), 'empty_direction': True, 'unknown_fallback': True}
    if args.output:
        Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
