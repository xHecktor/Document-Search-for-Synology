"""Complexity of the functions of the application (number of independent paths, as in McCabe).

    python scripts/complexity.py            functions above the limit, most complex first
    python scripts/complexity.py --write    lower the values in tests/complexity_baseline.json

``--write`` only lowers or removes entries. A new entry is an exception that needs a ``reason`` and the consent of
the lead, and is added by hand. The test run (``test_run*.py``) is not measured.
"""
import argparse
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'tests' / 'complexity_baseline.json'
LIMIT = 20
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
BRANCHES = (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.Assert)


def complexity(function):
    """1 plus one per branch, boolean operator, comprehension and case. The branches of nested functions count,
    the nested functions and lambdas themselves do not (a table of signal connections is not complex)."""
    value = 1
    for node in ast.walk(function):
        if isinstance(node, BRANCHES):
            value += 1
        elif isinstance(node, ast.BoolOp):
            value += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            value += 1 + len(node.ifs)
        elif isinstance(node, ast.Match):
            value += len(node.cases)
    return value


def functions(tree, prefix=''):
    """(qualified name, node) of all functions outside other functions."""
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, FUNCTIONS):
            yield prefix + node.name, node
        elif isinstance(node, ast.ClassDef):
            yield from functions(node, f'{prefix}{node.name}.')
        elif not isinstance(node, (ast.expr, ast.Lambda)):
            yield from functions(node, prefix)


def measured(root=ROOT, limit=LIMIT):
    """``{file:function: complexity}`` above the limit; the highest value counts for a name defined twice."""
    result = {}
    for path in sorted((root / 'document_search').rglob('*.py')) + [root / 'main.py']:
        if path.name.startswith('test_run'):
            continue
        file = path.relative_to(root).as_posix()
        for name, node in functions(ast.parse(path.read_text(encoding='utf-8-sig'))):
            value = complexity(node)
            if value > limit:
                key = f'{file}:{name}'
                result[key] = max(value, result.get(key, 0))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--write', action='store_true', help='lower the values of the baseline')
    options = parser.parse_args()
    found = measured()
    if options.write:
        baseline = json.loads(BASELINE.read_text(encoding='utf-8'))
        lowered = {key: dict(entry, max=min(entry['max'], found[key]))
                   for key, entry in sorted(baseline.items()) if key in found}
        BASELINE.write_text(json.dumps(lowered, indent=1) + '\n', encoding='utf-8')
        print(f'{len(baseline) - len(lowered)} entries removed, {len(lowered)} left')
        return 0
    for key, value in sorted(found.items(), key=lambda item: -item[1]):
        print(f'{value:4} {key}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
