"""Map without a deadlock: load QML asynchronously even when ``notify`` is overridden in Python.

Each case runs in a process of its own with a time limit (``tests/photo_map_load_probe.py``): a deadlock between the main
thread (GIL) and the QML loader thread could not be stopped in the test process. Linux has no WebView2; instead of
``map.qml`` the map loads a minimal QML file with ``import QtQuick``.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIMEOUT_S = 60
MINIMAL = 'import QtQuick\nItem { width: 100; height: 100 }\n'
BROKEN = 'import QtQuick\nItem { nope: 1 }\n'


def probe(kind, text):
    try:
        from PySide6.QtQuick import QQuickView  # noqa: F401
    except ImportError:
        raise unittest.SkipTest('QtQuick fehlt')
    with tempfile.TemporaryDirectory() as folder:
        qml = Path(folder) / 'karte.qml'
        qml.write_text(text, encoding='utf-8')
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software',
                   QT_STYLE_OVERRIDE='Fusion', PYTHONFAULTHANDLER='1', PYTHONIOENCODING='utf-8')
        try:
            done = subprocess.run([sys.executable, '-m', 'tests.photo_map_load_probe', kind, str(qml)], cwd=ROOT, env=env,
                                  capture_output=True, encoding='utf-8', errors='replace', timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            raise AssertionError(f'{kind}: nach {TIMEOUT_S} s keine Antwort (Deadlock beim Laden der QML-Datei?)')
    lines = [line for line in done.stdout.splitlines() if line.startswith('{')]
    if done.returncode or not lines:
        raise AssertionError(f'{kind}: Rückgabe {done.returncode}\n{done.stderr[-2000:]}')
    return json.loads(lines[-1])


class AsyncQmlTests(unittest.TestCase):
    def test_view_loads_under_python_notify(self):
        values = probe('ansicht', MINIMAL)
        self.assertEqual(values['status'], 'ready', values)
        self.assertTrue(values['root'])
        self.assertLess(values['zurueck_ms'], 5000)  # load_view returns before compiling

    def test_view_reports_errors(self):
        values = probe('ansicht', BROKEN)
        self.assertEqual(values['status'], 'failed', values)
        self.assertIn('nope', values['error'])


class PhotoMapTests(unittest.TestCase):
    def test_map_start_with_testlauf_application_does_not_block(self):
        values = probe('karte', MINIMAL)
        self.assertEqual(values['zustaende'][-2:], ['qml_start', 'qml_ready'], values)
        self.assertTrue(values['wurzel'])
        self.assertEqual(values['fehler'], [])

    def test_map_qml_error_goes_through_load_failed(self):
        values = probe('karte', BROKEN)
        self.assertEqual(values['zustaende'][-1], 'qml', values)
        self.assertEqual(values['hinweis'], 'The map view could not be loaded.')
        self.assertEqual([error['phase'] for error in values['fehler']], ['qml'])


class NoSynchronousQmlTests(unittest.TestCase):
    def test_no_synchronous_qml_loading_in_the_app(self):
        # No ``setSource``/``QQmlEngine.load`` on QML files except in the reproduction case of the probe.
        import re

        pattern = re.compile(r'\.setSource\(\s*QUrl|QQmlApplicationEngine|\.load\(\s*QUrl|QQuickWidget')
        found = [f'{path.relative_to(ROOT)}:{number}' for path in (ROOT / 'document_search').rglob('*.py')
                 for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1)
                 if pattern.search(line)]
        self.assertEqual(found, [])
