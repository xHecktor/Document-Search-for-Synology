"""Audit fixed German display formats and exercise the regional presentation."""

import ast
from collections import Counter
from pathlib import Path
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "document_search"

# Replacements here parse an input or a protocol value.
EXCEPTIONS = {
    ("api_diagnostics/filter_validation.py", "comma to point"): (2, "Developer report input"),
    ("preview/tabular.py", "comma to point"): (1, "Spreadsheet value detection"),
    ("search/criteria.py", "comma to point"): (1, "Search condition input"),
    ("search/local_match.py", "comma to point"): (1, "Numeric matching"),
    ("search/synology.py", "comma to point"): (1, "NAS condition input"),
    ("ui/result_cell_formatting.py", "comma to point"): (1, "Camera metadata parsing"),
}
INVENTORY = {('diagnostics.py', 'German date'): 1,
 ('formatting.py', 'comma to point'): 2,
 ('formatting.py', 'point to comma'): 1,
 ('preview/tabular.py', 'comma to point'): 1,
 ('search/condition_text.py', 'point to comma'): 1,
 ('search/count_presentation.py', 'comma to point'): 1,
 ('search/interpretation.py', 'German date'): 2,
 ('search/related_terms.py', 'German date'): 1,
 ('search/result_memory.py', 'comma to point'): 1,
 ('ui/abbyy_task_form.py', 'German date'): 1,
 ('ui/component_table.py', 'German date'): 3,
 ('ui/credential_panel.py', 'German date'): 1,
 ('ui/download_history.py', 'German date'): 1,
 ('ui/history_presentation.py', 'German date'): 2,
 ('ui/main/connection.py', 'German date'): 1,
 ('ui/main/search_presentation.py', 'German locale'): 1,
 ('ui/main/tools.py', 'German date'): 1,
 ('ui/pdf_audit_exchange.py', 'German date'): 1,
 ('ui/pdf_audit_scan.py', 'German date'): 2,
 ('ui/pdf_audit_workers.py', 'German date'): 1,
 ('ui/preview/details.py', 'German date'): 2,
 ('ui/result_cell_formatting.py', 'German date'): 3,
 ('ui/results_model.py', 'German locale'): 1,
 ('ui/results_status.py', 'German locale'): 1,
 ('ui/search_snapshot.py', 'German date'): 1,
 ('ui/settings_accounts.py', 'German date'): 1,
 ('ui/settings_diagnosis.py', 'German date'): 2,
 ('ui/settings_pages.py', 'German date'): 1,
 ('ui/settings_processing.py', 'point to comma'): 1,
 ('ui/settings_structure.py', 'German date'): 2}


def fixed_formats(source=SOURCE):
    found = Counter()
    for path in sorted(source.rglob("*.py")):
        relative = path.relative_to(source).as_posix()
        if relative.startswith("ui/kit/"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                kind = fixed_format(node)
                if kind:
                    found[relative, kind] += 1
    return found


def fixed_format(call):
    function = call.func
    if isinstance(function, ast.Attribute):
        if function.attr == "strftime" and call.args:
            if any(isinstance(part, ast.Constant) and isinstance(part.value, str)
                   and "%d.%m" in part.value for part in ast.walk(call.args[0])):
                return "German date"
        if function.attr == "replace" and len(call.args) >= 2:
            args = tuple(arg.value if isinstance(arg, ast.Constant) else None for arg in call.args[:2])
            return {(",", "."): "comma to point", (".", ","): "point to comma"}.get(args)
    if isinstance(function, ast.Name) and function.id == "QLocale":
        if any(isinstance(part, ast.Attribute) and part.attr == "German"
               or isinstance(part, ast.Constant) and part.value in ("de", "de_DE")
               for arg in call.args for part in ast.walk(arg)):
            return "German locale"
    return None


class FixedFormatTests(unittest.TestCase):
    def test_fixed_formats_are_documented(self):
        exceptions = {key: count for key, (count, reason) in EXCEPTIONS.items() if reason}
        self.assertEqual(fixed_formats(), Counter(exceptions) + Counter(INVENTORY))


if __name__ == "__main__":
    unittest.main()
