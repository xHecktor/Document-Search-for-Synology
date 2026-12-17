"""Runner integration uses only synthetic modules outside the real test tree."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import run_test_modules as runner


class TestModuleRunner(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "tests").mkdir()
        (self.root / "scripts").mkdir()
        source = Path(runner.__file__).read_text(encoding="utf-8")
        (self.root / "scripts/run_test_modules.py").write_text(source, encoding="utf-8")
        (self.root / "scripts/run_tests.py").write_text(
            "import os, unittest\n"
            "suite = unittest.defaultTestLoader.discover('tests', pattern=os.environ['SDS_TEST_PATTERN'])\n"
            "result = unittest.TextTestRunner(verbosity=2).run(suite)\n"
            "raise SystemExit(0 if result.wasSuccessful() else 1)\n", encoding="utf-8")

    def module(self, name, *, fails=False, tests=1):
        source = "import sys, unittest\nclass Example(unittest.TestCase):\n"
        for index in range(tests):
            source += (
                f"    def test_{index}(self):\n"
                f"        print('synthetic stdout: {name}', flush=True)\n"
                f"        print('synthetic stderr: {name}', file=sys.stderr, flush=True)\n"
                + ("        self.fail('Synthetischer Modulfehler')\n" if fails else "        self.assertTrue(True)\n"))
        (self.root / "tests" / name).write_text(source, encoding="utf-8")

    def run_fixture(self, *args, verbose=False, github=False):
        return subprocess.run(
            [sys.executable, str(self.root / "scripts/run_test_modules.py"), *args],
            cwd=self.root, capture_output=True, text=True, encoding="utf-8", timeout=15,
            env=dict(os.environ, SDS_TEST_VERBOSE="1" if verbose else "",
                     GITHUB_ACTIONS="true" if github else "false"))

    def test_success_is_one_line_with_test_count_and_unchanged_footer(self):
        self.module("test_pass.py")
        result = self.run_fixture()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertRegex(lines[0], r"^ok    test_pass\.py  \(\d+\.\d s, 1 Tests\)$")
        self.assertRegex(lines[1], r"^Total duration: \d+\.\d s$")
        self.assertEqual(lines[2], "Modules: 1; failed: []")

    def test_child_data_paths_are_fresh_shared_and_cleaned(self):
        names = ('LOCALAPPDATA', 'XDG_CACHE_HOME', 'XDG_DATA_HOME')
        reports = [self.root / f'paths-{index}.json' for index in range(2)]
        override = self.root / 'fixture-localappdata'
        override.mkdir()
        for index, report in enumerate(reports):
            path = self.root / 'tests' / f'test_paths_{index}.py'
            path.write_text(
                'import json, os, pathlib, subprocess, sys, unittest\n'
                'class Example(unittest.TestCase):\n'
                '    def test_paths(self):\n'
                f'        paths = {{name: os.environ[name] for name in {names!r}}}\n'
                '        for value in paths.values():\n'
                '            self.assertTrue(pathlib.Path(value).is_dir())\n'
                f'            (pathlib.Path(value) / {path.name!r}).touch()\n'
                f'        pathlib.Path({str(report)!r}).write_text(json.dumps(paths), encoding="utf-8")\n'
                f'        os.environ["LOCALAPPDATA"] = {str(override)!r}\n'
                '        value = subprocess.check_output([sys.executable, "-c", '
                '"import os, sys; sys.stdout.write(os.environ[\'LOCALAPPDATA\'])"], encoding="utf-8")\n'
                '        self.assertEqual(value, os.environ["LOCALAPPDATA"])\n', encoding='utf-8')
        original = dict.fromkeys(names, str(self.root / 'previous'))
        with patch.dict(os.environ, original):
            for args in ((), ('--jobs', '2')):
                with self.subTest(args=args):
                    result = self.run_fixture(*args)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    first, second = [json.loads(report.read_text(encoding='utf-8')) for report in reports]
                    self.assertEqual(first, second)
                    self.assertNotEqual(first, original)
                    self.assertEqual({name: os.environ[name] for name in names}, original)
                    parent = {Path(value).parent for value in first.values()}
                    self.assertEqual(len(parent), 1)
                    self.assertFalse(parent.pop().exists())
        self.assertTrue(override.is_dir())

    def test_windows_font_directory_defaults_and_preserves_a_choice(self):
        windows = self.root / 'windows'
        for font_directory in (None, 'alternative-fonts'):
            with self.subTest(font_directory=font_directory), tempfile.TemporaryDirectory() as folder:
                original = {'WINDIR': str(windows)}
                if font_directory is not None:
                    original['QT_QPA_FONTDIR'] = font_directory
                with patch.object(runner.sys, 'platform', 'win32'), patch.dict(os.environ, original, clear=True):
                    environment = runner.test_environment(Path(folder))
                self.assertEqual(environment['QT_QPA_FONTDIR'], font_directory or str(windows / 'Fonts'))

    def test_failure_keeps_both_streams_annotation_and_later_modules(self):
        self.module("test_a_pass.py")
        self.module("test_b_fail.py", fails=True)
        self.module("test_c_pass.py", tests=2)
        result = self.run_fixture(github=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("FEHLER test_b_fail.py\n", result.stdout)
        for text in ("synthetic stdout: test_b_fail.py", "synthetic stderr: test_b_fail.py",
                     "Traceback (most recent call last)", "AssertionError: Synthetischer Modulfehler"):
            self.assertIn(text, result.stdout)
        self.assertNotIn("synthetic stdout: test_a_pass.py", result.stdout)
        self.assertNotIn("synthetic stderr: test_c_pass.py", result.stdout)
        self.assertRegex(result.stdout, r"ok    test_c_pass\.py  \(\d+\.\d s, 2 Tests\)")
        self.assertIn("::error title=Testmodul fehlgeschlagen::test_b_fail.py: 1", result.stdout)
        self.assertTrue(result.stdout.endswith("Modules: 3; failed: [('test_b_fail.py', 1)]\n"))

    def test_ci_retries_failed_module_once_and_warns(self):
        marker = self.root / "erster-lauf"
        (self.root / "tests" / "test_flaky.py").write_text(
            "import pathlib, unittest\n"
            "class Example(unittest.TestCase):\n"
            "    def test_once(self):\n"
            f"        marker = pathlib.Path({str(marker)!r})\n"
            "        if not marker.exists():\n"
            "            marker.write_text('x')\n"
            "            self.fail('Synthetisch wackelig')\n", encoding="utf-8")
        result = self.run_fixture(github=True)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("::warning title=Wackeliger Test::test_flaky.py", result.stdout)
        self.assertTrue(result.stdout.endswith("Modules: 1; failed: []\n"))
        marker.unlink()
        local = self.run_fixture()
        self.assertEqual(local.returncode, 1)

    def test_verbose_restores_module_banners_and_success_output(self):
        self.module("test_a_pass.py")
        self.module("test_b_fail.py", fails=True)
        result = self.run_fixture(verbose=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("=== test_a_pass.py ===", result.stdout)
        self.assertIn("=== test_b_fail.py ===", result.stdout)
        self.assertIn("synthetic stdout: test_a_pass.py", result.stdout)
        self.assertIn("synthetic stderr: test_a_pass.py", result.stderr)
        self.assertIn("AssertionError: Synthetischer Modulfehler", result.stderr)
        self.assertNotIn("ok    ", result.stdout)
        self.assertIn("Modules: 2; failed: [('test_b_fail.py', 1)]", result.stdout)

    def test_child_output_uses_utf8_even_when_parent_io_is_cp1252(self):
        for verbose in (False,True):
            for fails in (False,True):
                self.module('test_unicode.py',fails=fails)
                path=self.root/'tests/test_unicode.py'
                path.write_text("print('Synthetischer Pfeil →', flush=True)\n"+path.read_text(encoding='utf-8'),encoding='utf-8')
                with self.subTest(verbose=verbose,fails=fails),patch.dict(os.environ,PYTHONIOENCODING='cp1252'):
                    result=self.run_fixture(verbose=verbose)
                self.assertEqual(result.returncode,int(fails),result.stdout+result.stderr)
                self.assertNotIn('UnicodeEncodeError',result.stdout+result.stderr)
                if verbose or fails:self.assertIn('Synthetischer Pfeil →',result.stdout)

    def test_timeout_retains_partial_bytes_or_text_and_annotation(self):
        self.module("test_timeout.py")
        for stdout, stderr in ((b"partial stdout", b"partial stderr"), ("partial stdout", "partial stderr")):
            with self.subTest(stdout=stdout):
                error = subprocess.TimeoutExpired("synthetic", 300, output=stdout, stderr=stderr)
                output = io.StringIO()
                with patch.object(runner, "ROOT", self.root), patch.dict(os.environ, SDS_TEST_VERBOSE="", GITHUB_ACTIONS="true"), patch.object(runner.subprocess, "run", side_effect=error), redirect_stdout(output):
                    code = runner.main([])
                self.assertEqual(code, 1)
                text = output.getvalue()
                self.assertIn("FEHLER test_timeout.py\npartial stdout\npartial stderr\n", text)
                self.assertIn("Zeitüberschreitung nach 300 s", text)
                self.assertIn("::error title=Testmodul fehlgeschlagen::test_timeout.py: timeout", text)
                self.assertTrue(text.endswith("Modules: 1; failed: [('test_timeout.py', 'timeout')]\n"))

    # Teil O: Auswahl, parallele Ausführung, serielle Liste, langsamste Module.
    def test_selection_by_name_path_and_pattern(self):
        for name in ("test_ui_kit_a.py", "test_ui_kit_b.py", "test_other.py"):
            self.module(name)
        for args, expected in ((("test_other.py",), ["test_other.py"]), (("tests/test_other.py",), ["test_other.py"]),
                               (("test_other",), ["test_other.py"]), (("test_ui_kit*",), ["test_ui_kit_a.py", "test_ui_kit_b.py"])):
            with self.subTest(args=args):
                result = self.run_fixture(*args)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                ran = re.findall(r"^ok    (\S+)", result.stdout, re.MULTILINE)
                self.assertEqual(sorted(ran), expected)
                self.assertIn(f"Modules: {len(expected)}; failed: []", result.stdout)

    def test_unknown_module_is_an_error_not_a_full_run(self):
        self.module("test_pass.py")
        result = self.run_fixture("test_pass.py", "test_fehlt.py")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Unbekannte Testmodule: test_fehlt.py", result.stderr)
        self.assertNotIn("ok    test_pass.py", result.stdout)

    def test_parallel_jobs_run_at_the_same_time_and_report_failures(self):
        marker = self.root / "gleichzeitig"
        marker.mkdir()
        for name in ("test_a.py", "test_b.py"):
            (self.root / "tests" / name).write_text(
                "import pathlib, time, unittest\n"
                "class Example(unittest.TestCase):\n"
                "    def test_wait(self):\n"
                f"        folder = pathlib.Path({str(marker)!r})\n"
                f"        (folder / {name!r}).write_text('x')\n"
                "        deadline = time.monotonic() + 10\n"
                "        while len(list(folder.iterdir())) < 2 and time.monotonic() < deadline:\n"
                "            time.sleep(0.02)\n"
                "        self.assertEqual(len(list(folder.iterdir())), 2)\n", encoding="utf-8")
        self.module("test_c_fail.py", fails=True)
        result = self.run_fixture("--jobs", "2", "--slowest", "2")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"ok    test_a\.py")
        self.assertRegex(result.stdout, r"ok    test_b\.py")
        self.assertIn("FEHLER test_c_fail.py\n", result.stdout)
        self.assertIn("AssertionError: Synthetischer Modulfehler", result.stdout)
        self.assertRegex(result.stdout, r"Langsamste Module \(2\):\n +\d+\.\d s  test_")
        self.assertTrue(result.stdout.endswith("Modules: 3; failed: [('test_c_fail.py', 1)]\n"))

    def test_serial_list_runs_after_the_parallel_block(self):
        order = self.root / "reihenfolge.txt"
        for name in ("test_a.py", "test_b_seriell.py", "test_c.py"):
            (self.root / "tests" / name).write_text(
                "import pathlib, unittest\n"
                "class Example(unittest.TestCase):\n"
                "    def test_order(self):\n"
                f"        with open({str(order)!r}, 'a') as stream: stream.write({name!r} + '\\n')\n", encoding="utf-8")
        (self.root / "tests/seriell.txt").write_text("# Grund\ntest_b_seriell.py  # misst Zeiten\n", encoding="utf-8")
        result = self.run_fixture("--jobs", "2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(order.read_text(encoding='utf-8').splitlines()[-1], "test_b_seriell.py")
        self.assertEqual(result.stdout.splitlines()[2], next(line for line in result.stdout.splitlines() if "test_b_seriell" in line))

    def test_timeout_in_parallel_block_fails_with_exit_code(self):
        self.module("test_a.py")
        self.module("test_b.py")
        error = subprocess.TimeoutExpired("synthetic", 300, output="partial", stderr="")
        output = io.StringIO()
        real = runner.subprocess.run

        def run(command, **options):
            if options.get("env", {}).get("SDS_TEST_PATTERN") == "test_b.py":
                raise error
            return real(command, **options)

        with patch.object(runner, "ROOT", self.root), patch.dict(os.environ, SDS_TEST_VERBOSE="", GITHUB_ACTIONS="false"), \
                patch.object(runner.subprocess, "run", side_effect=run), redirect_stdout(output):
            code = runner.main(["--jobs", "2"])
        self.assertEqual(code, 1)
        self.assertIn("Zeitüberschreitung nach 300 s", output.getvalue())
        self.assertTrue(output.getvalue().endswith("Modules: 2; failed: [('test_b.py', 'timeout')]\n"))

    def test_jobs_auto_uses_cores_up_to_four(self):
        with patch.object(runner.os, "cpu_count", return_value=16):
            self.assertEqual(runner.jobs_value("auto"), 4)
        with patch.object(runner.os, "cpu_count", return_value=2):
            self.assertEqual(runner.jobs_value("auto"), 2)

    def test_repository_serial_list_names_existing_modules(self):
        root = Path(runner.__file__).resolve().parents[1]
        names = runner.serial_names(root)
        self.assertIn("test_nacharbeit_0421.py", names)
        self.assertLessEqual(names, {path.name for path in (root / "tests").glob("test*.py")})


class ShardTests(unittest.TestCase):
    def test_parts_cover_every_module_once_and_balance_known_durations(self):
        modules = [Path(f"test_{number:03d}.py") for number in range(40)]
        durations = {"test_000.py": 200.0, "test_001.py": 190.0, "test_002.py": 180.0, "test_003.py": 170.0}
        parts = [runner.shard_modules(modules, index, 4, durations) for index in range(1, 5)]
        names = [module.name for part in parts for module in part]
        self.assertEqual(sorted(names), sorted(module.name for module in modules))
        self.assertEqual(len(names), len(set(names)))
        for long_module in durations:
            self.assertEqual(sum(long_module in {module.name for module in part} for part in parts), 1)
        self.assertEqual([len([m for m in part if m.name in durations]) for part in parts], [1, 1, 1, 1])
        self.assertEqual(parts, [runner.shard_modules(modules, index, 4, durations) for index in range(1, 5)])

    def test_shard_argument_and_duration_file(self):
        self.assertEqual(runner.shard_value("2/4"), (2, 4))
        for wrong in ("0/4", "5/4", "x", "1-4"):
            with self.assertRaises(Exception):
                runner.shard_value(wrong)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "tests").mkdir()
            (root / "tests/ci-dauer.txt").write_text("\n".join(["# note", "test_a.py 12.5", "test_b.py x", "broken", ""]), encoding="utf-8")
            self.assertEqual(runner.known_durations(root), {"test_a.py": 12.5})
        self.assertTrue(runner.known_durations(Path(runner.ROOT)))
