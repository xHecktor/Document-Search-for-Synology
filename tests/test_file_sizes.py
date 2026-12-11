"""Bound UI modules and freeze the remaining pre-existing exceptions."""
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
# This ceiling is immutable: the editable exception list may only shrink.
ORIGINAL = {'document_search/ui/condition_row.py': 807,
            'document_search/ui/pdf_viewer.py': 899}

class FileSizeTests(unittest.TestCase):
    def test_ui_files_stay_within_their_limit(self):
        exceptions = json.loads(Path(__file__).with_name('file_sizes_baseline.json').read_text(encoding='utf-8'))
        self.assertLessEqual(set(exceptions), set(ORIGINAL))
        for name, entry in exceptions.items():
            self.assertTrue(entry['reason'].strip(), name)
            self.assertLessEqual(entry['max_lines'], ORIGINAL[name], name)
            self.assertGreater(len((ROOT/name).read_text(encoding='utf-8').splitlines()), 800, name + ': remove obsolete exception')
        for path in (ROOT/'document_search/ui').rglob('*.py'):
            if 'kit' in path.relative_to(ROOT/'document_search/ui').parts:
                continue
            name = path.relative_to(ROOT).as_posix()
            with self.subTest(file=name):
                self.assertLessEqual(len(path.read_text(encoding='utf-8').splitlines()), exceptions.get(name, {}).get('max_lines', 800))

    def test_refactored_entry_points_stay_below_600(self):
        for name in ('pdf_audit_dialog.py', 'main_window.py', 'main/search_flow.py'):
            with self.subTest(file=name):
                self.assertLess(len((ROOT/'document_search/ui'/name).read_text(encoding='utf-8').splitlines()), 600)
