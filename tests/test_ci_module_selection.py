import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts import ci_module_selection as selection


class CiModuleSelectionTests(unittest.TestCase):
    def run_main(self, **env):
        values = {'INPUT_MODULES': '', 'INPUT_OS': '', 'INPUT_REPEAT': ''}
        values.update(env)
        out = StringIO()
        with patch.dict(os.environ, values), redirect_stdout(out):
            code = selection.main([])
        return code, dict(line.split('=', 1) for line in out.getvalue().splitlines())

    def test_repository_list_is_empty(self):
        self.assertEqual(selection.listed_modules(), [])
        self.assertEqual(selection.main(['--check-empty']), 0)

    def test_manual_input_selects_modules_runners_and_repeat(self):
        code, out = self.run_main(INPUT_MODULES='test_ci_module_selection test_ocr*', INPUT_OS='windows', INPUT_REPEAT='3')
        self.assertEqual(code, 0)
        self.assertEqual(out['modules'], 'test_ci_module_selection test_ocr*')
        self.assertEqual(out['matrix'], '["windows-latest"]')
        self.assertEqual(out['repeat'], '3')

    def test_list_file_ignores_comments(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'ci-modules.txt'
            path.write_text('# comment\ntest_a test_b  # why\n\ntest_c*\n', encoding='utf-8')
            self.assertEqual(selection.listed_modules(path), ['test_a', 'test_b', 'test_c*'])

    def test_shell_characters_and_unknown_modules_are_rejected(self):
        for name in ('test_ui;rm', '$(id)', 'test_ui`x`', '../x', 'test_does_not_exist_anywhere'):
            with self.subTest(name=name), self.assertRaises(SystemExit):
                selection.checked([name])

    def test_repeat_and_runner_are_bounded(self):
        with self.assertRaises(SystemExit):
            selection.repeat_value('11')
        with self.assertRaises(SystemExit):
            self.run_main(INPUT_MODULES='test_ci_module_selection', INPUT_OS='mac')


if __name__ == '__main__':
    unittest.main()
