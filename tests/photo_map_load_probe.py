"""Load the map while ``notify`` is overridden, in a process of its own.

Called from ``tests/test_photo_map_load.py`` with a time limit (a deadlock cannot be stopped inside the same process).
``python -m tests.photo_map_load_probe <kind> <qml>``; prints one JSON line.

Kinds: ``ansicht`` (``qml_loading.load_view`` in a ``QQuickView``), ``karte`` (``PhotoMap`` through the test run step
``karten_start`` with ``TestlaufApplication``), ``setsource`` (the old synchronous ``setSource``, only to reproduce
the deadlock), ``setsource_testlauf`` (the same with ``TestlaufApplication``). No wrapper overrides ``notify`` any
more, so ``setsource`` and ``setsource_testlauf`` run through (test in ``tests/test_notify_wrapper.py``).
"""
import json
import os
import sys
import time
import unittest
from tests.waiting import wait_for


def run_view(app, qml):
    from PySide6.QtQuick import QQuickView
    from shiboken6 import delete

    from document_search.ui.qml_loading import load_view

    view = QQuickView()
    result = {}
    started = time.perf_counter()
    try:
        load_view(view, qml, ready=lambda root: result.update(status='ready', root=root is view.rootObject()),
                  failed=lambda text: result.update(status='failed', error=text))
        result['returned_ms'] = round((time.perf_counter() - started) * 1000)
        wait_for(lambda: 'status' in result, state=lambda: view.status().name)
    finally:
        delete(view)
    result['duration_ms'] = round((time.perf_counter() - started) * 1000)
    return result


def run_setsource(app, qml):
    from PySide6.QtCore import QUrl
    from PySide6.QtQuick import QQuickView

    view = QQuickView()
    view.setSource(QUrl.fromLocalFile(qml))
    return dict(status=view.status().name)


def run_map(app, qml):
    from pathlib import Path
    from unittest import mock

    from document_search.testlauf_karte_start import map_start_step
    from document_search.ui import photo_map
    from tests.test_user_way_steps import window_runner

    case = unittest.TestCase()
    try:
        runner = window_runner(case)
        window = runner.window
        app.watch_window(window)
        window.resize(1200, 800)
        window.show()
        events = []
        real = photo_map.diagnostics.event
        record = lambda name, **values: (events.append(dict(name=name, **values)), real(name, **values))[1]
        with mock.patch.object(photo_map, 'embedded_map_available', lambda: True), \
                mock.patch.object(photo_map, 'MAP_QML', Path(qml)), \
                mock.patch.object(photo_map.diagnostics, 'event', record):
            started = time.perf_counter()
            map_start_step(runner, verify_webview=False)
            view = window.tiles.photo_map
            states = lambda: [e.get('state') for e in events if e['name'] == 'photo_map_load']
            wait_for(lambda: {'qml_ready', 'qml'} & set(states()), state=states)
            result = dict(states=states(), duration_ms=round((time.perf_counter() - started) * 1000),
                          root=view.webview is not None and view.webview.rootObject() is not None,
                          notice=view.notice.text(),
                          errors=[e for e in events if e['name'] == 'photo_map_error'])
            view.shutdown()
        # On Windows the process sometimes crashed only while the window was torn down (``tearDown``,
        # ``delete(window)``, exit code 3), after the result was known. This checks loading the map, not the teardown:
        # print the result and end the process without tearing down.
        print(json.dumps(result, ensure_ascii=False, default=str), flush=True)
        sys.stderr.flush()
        import shutil
        shutil.rmtree(runner.directory, ignore_errors=True)
        os._exit(0)
    finally:
        case.doCleanups()


def main(kind, qml):
    from document_search.ui.splitter_metrics import QtEventApplication, TestlaufApplication

    app = (TestlaufApplication if kind in ('karte', 'setsource_testlauf') else QtEventApplication)([])
    runs = {'ansicht': run_view, 'karte': run_map, 'setsource': run_setsource, 'setsource_testlauf': run_setsource}
    result = runs[kind](app, qml)
    print(json.dumps(result, ensure_ascii=False, default=str), flush=True)


if __name__ == '__main__':
    main(*sys.argv[1:3])
