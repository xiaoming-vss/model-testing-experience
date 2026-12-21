#!/usr/bin/env python3
"""Validate three artifact schemas, unique IDs and cross-artifact references."""
import json
import re
import sys
from pathlib import Path

try:
    import jsonschema
except ImportError:
    sys.exit('缺少依赖：请安装 jsonschema；未完成校验。')

from material_checks import validate_material
from review_checks import validate_issues

ROOT = Path(__file__).resolve().parent.parent

def read(path):
    def no_duplicates(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'重复 JSON 键: {key}')
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding='utf-8'), object_pairs_hook=no_duplicates)

def validate_artifacts(material: dict, scope: dict, output: dict) -> list[str]:
    for artifact, schema_name in zip((material, scope, output), ('material.schema.json', 'scope.schema.json', 'output.schema.json')):
        schema = read(ROOT / 'references' / schema_name)
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(artifact)
    errors = validate_material(material, read(ROOT / "references/material.schema.json"))
    def collect(artifact, field, label):
        values = [entry['id'] for entry in artifact[field]]
        if len(values) != len(set(values)):
            errors.append(f'{label} ID 重复')
        return set(values)
    blocks = collect(material, 'materialBlocks', '材料块')
    mq = collect(material, 'questions', '材料问题')
    objects = collect(scope, 'testObjects', '测试对象')
    impacts = collect(scope, 'impactAreas', '影响范围')
    risks = collect(scope, 'risks', '风险')
    sq = collect(scope, 'openQuestions', '分析问题')
    collect(output, 'testPoints', '测试点')
    covered = {block for group in ('testObjects', 'impactAreas', 'risks', 'openQuestions')
               for row in scope[group] for block in row['sourceBlockIds']}
    ignored = {row['blockId'] for row in scope['nonTestableBlocks']}
    if covered & ignored or covered | ignored != blocks:
        errors.append('范围分析的材料块有遗漏、冲突或未知引用')

    def refs(entry, field, allowed, label):
        unknown = set(entry.get(field, [])) - allowed
        if unknown:
            errors.append(f'{label}.{field} 引用不存在: {sorted(unknown)}')
    targets = {'sourceBlockIds':blocks, 'sourceQuestionIds':mq, 'testObjectIds':objects, 'impactAreaIds':impacts, 'riskIds':risks}
    for field in ('testObjects', 'impactAreas', 'risks', 'openQuestions'):
        for entry in scope[field]:
            for key, allowed in targets.items(): refs(entry, key, allowed, f"{field} {entry['id']}")
    sources = {'confirmed': set(), 'unconfirmed': set()}
    for function in material['functions']:
        for section in function['sections']:
            for item in section['items']:
                if item['status'] in sources:
                    sources[item['status']].update(item['materialBlockIds'])
    pending = sources['unconfirmed'] - sources['confirmed']
    targets = {'materialBlockIds':blocks, 'testObjectIds':objects, 'impactAreaIds':impacts, 'riskIds':risks, 'materialQuestionIds':mq, 'scopeQuestionIds':sq}
    for point in output['testPoints']:
        for key, allowed in targets.items(): refs(point, key, allowed, f"testPoints {point['id']}")
        pid = point['id']
        if not re.fullmatch(r'tp-[1-9]\d*', pid):
            errors.append(f'测试点编号无效: {pid}')
        point_blocks = set(point['materialBlockIds'])
        confirmed = point.get('confirmedCriteria', {}).get('expectedResult')
        if not confirmed and point_blocks <= pending:
            errors.append(f'{pid} 仅引用待确认材料')
        collect(point, 'assertions', pid + ' 断言')
        for assertion in point['assertions']:
            aid = assertion['id']
            if not re.fullmatch(rf'{re.escape(pid)}\.a[1-9]\d*', aid):
                errors.append(f'{pid} 断言编号无效: {aid}')
            evidence = set(assertion['materialBlockIds'])
            if not evidence <= point_blocks:
                errors.append(f'{aid} 引用超出测试点依据')
            if not confirmed and not assertion.get('exclusionReason') and evidence <= pending:
                errors.append(f'{aid} 仅引用待确认材料')
            if assertion.get('needsReview') and 'exclusionReason' in assertion:
                errors.append(f'{aid} 已排除且待复核')
            if 'reviewReason' in assertion and not assertion.get('needsReview'):
                errors.append(f'{aid} 复核原因缺少待复核标记')
    errors.extend(validate_issues(output.get('reviewIssues', []), material, scope, output))
    if output['reviewStatus'] == 'independent_reviewed' and output.get('reviewIssues'):
        errors.append('independent_reviewed 不能包含未解决的 reviewIssues')
    return errors


def main():
    if len(sys.argv) != 4:
        print('用法: validate.py <材料.json> <范围分析.json> <结果.json>', file=sys.stderr)
        return 2
    try:
        errors = validate_artifacts(*(read(path) for path in sys.argv[1:]))
        if errors:
            raise ValueError('\n'.join(errors))
    except (OSError, ValueError, KeyError, TypeError, jsonschema.ValidationError, jsonschema.SchemaError) as exc:
        print(f'校验失败: {exc}', file=sys.stderr)
        return 1
    print('结构、ID、引用和审查状态一致性校验通过；不代表版本配套、实际审核完成、语义正确或覆盖完整。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
