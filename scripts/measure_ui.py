"""Measure how long the interface is blocked: start, "PDF check", settings, typing.

``python scripts/measure_ui.py [--repeat 3] [--json file]`` opens the main window with ``DemoService`` and
invented data in an empty temporary profile, runs each step and prints one line per step:

- ``total``: time from the action until the window has nothing more to do,
- ``longest``: the longest time during which the event loop did not run (what a user feels as a hang),
- ``over 50 ms``: all such times above 50 ms,
- ``where``: the code of the app that ran during them, most frequent first; ``qt`` means Qt itself.

A second line follows if one run was much slower than the median; it names the code of that run.

Times depend on the computer. Compare only runs on the same kind of computer, before and after a change. Windows
is several times slower here than Linux, so measure there: on a draft pull request list ``test_measure_ui.py`` in
``tests/ci-modules.txt``; the numbers are in the log of the Windows job.
"""

import argparse
import collections
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SLOW_MS = 50
# Code of the measurement itself and of the filters every event passes.
IGNORED = ("measure_ui.py", "latency.py")


class Loop:
    """Runs the event loop step by step and samples the main thread while one step takes long."""

    def __init__(self, app):
        self.app, self.started, self.where = app, None, collections.Counter()
        self.main = threading.get_ident()
        self.stopped = threading.Event()
        threading.Thread(target=self.sample, daemon=True).start()

    def sample(self):
        expected = time.perf_counter() + 0.005
        while not self.stopped.wait(0.005):
            started, now = self.started, time.perf_counter()
            late, expected = now - expected, now + 0.005
            if started is not None and late > 0.05:
                # Nobody could run Python in this time: a thread kept the interpreter lock.
                self.where[f"no thread for {round(late * 1000)} ms ({self.other_threads()})"] += 1
            if started is None or time.perf_counter() - started < 0.02:
                continue
            frame, name = sys._current_frames().get(self.main), "qt"
            while frame is not None:
                path = Path(frame.f_code.co_filename)
                if "document_search" in path.parts and path.name not in IGNORED:
                    name = f"{path.name}:{frame.f_code.co_name}:{frame.f_lineno}"
                    break
                frame = frame.f_back
            # A kept frame keeps its QPainter: painting would go on after ``paintEvent`` and crash Qt.
            del frame
            self.where[name] += 1

    def other_threads(self):
        """Where the other threads are; one of them probably held the lock."""
        places = []
        for identity, frame in sys._current_frames().items():
            if identity in (self.main, threading.get_ident()):
                continue
            names = []
            while frame is not None and len(names) < 3:
                names.append(f"{Path(frame.f_code.co_filename).name}:{frame.f_code.co_name}:{frame.f_lineno}")
                frame = frame.f_back
            places.append(" < ".join(names))
        return "; ".join(places) or "no other thread"

    def run(self, action, *, quiet_s=0.6, at_least_s=0.0, limit_s=20.0):
        """Run ``action`` and then the loop until nothing took longer than 5 ms for ``quiet_s``."""
        self.where.clear()
        times = []

        def timed(call):
            self.started = time.perf_counter()
            call()
            elapsed = (time.perf_counter() - self.started) * 1000
            self.started = None
            times.append(elapsed)
            return elapsed

        begun = time.perf_counter()
        timed(action)
        last_work = time.perf_counter()
        while True:
            if timed(self.app.processEvents) > 5:
                last_work = time.perf_counter()
            now = time.perf_counter()
            if now - begun > limit_s or (now - last_work > quiet_s and now - begun > at_least_s):
                break
            time.sleep(0.002)
        return dict(total=round((last_work - begun) * 1000), longest=round(max(times)),
                    slow=[round(value) for value in times if value > SLOW_MS],
                    where=self.where.most_common(6))


def measure():
    from PySide6.QtCore import QSettings
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from document_search.config.settings import Config, SettingsStore
    from document_search.ui.theme import apply_application_style

    app = QApplication([])
    apply_application_style(app)
    app.setQuitOnLastWindowClosed(False)
    loop, results = Loop(app), {}
    with tempfile.TemporaryDirectory(prefix="measure-ui-", ignore_cleanup_errors=True) as folder:
        for name in ("LOCALAPPDATA", "APPDATA", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
            os.environ[name] = folder
        from document_search.ui.demo import DemoService
        from document_search.ui.main_window import MainWindow
        from document_search.ui.settings_pages import PAGE_KEYS

        config = Config(history_enabled=False, spelling_enabled=False)
        layout = QSettings(str(Path(folder) / "layout.ini"), QSettings.Format.IniFormat)
        created = []
        results["window"] = loop.run(lambda: created.append(MainWindow(
            config, SettingsStore(Path(folder) / "settings.json"), service=DemoService(config),
            service_factory=DemoService, demo=True, auto_check_updates=False, check_session_on_start=False,
            layout_settings=layout)))
        window = created[0]
        # The first paint schedules the preparation of "PDF check"; here it is a step of its own.
        prepare, window.prepare_pdf_audit_in_idle = window.prepare_pdf_audit_in_idle, lambda: None
        results["start"] = loop.run(window.show, at_least_s=2)
        results["pdf_prepare"] = loop.run(prepare)
        results["pdf_open"] = loop.run(window.open_pdf_audit)
        audit = window.pdf_audit_dialog
        if audit is not None:
            audit.close()
        opened = []

        def settings():
            dialog = window.prepare_settings()
            opened.append(dialog)
            dialog.show()

        results["settings_first"] = loop.run(settings)
        for page in PAGE_KEYS[1:]:
            results[f"settings_{page}"] = loop.run(lambda page=page: opened[-1].tabs.set_page(page))
        opened[-1].hide()
        results["settings_again"] = loop.run(settings)
        opened[-1].hide()
        window.search_input.setFocus()
        results["typing"] = loop.run(lambda: QTest.keyClicks(window.search_input, "invoice"))
        results["search"] = loop.run(window.search_button.click)
        loop.stopped.set()
        print("RESULT " + json.dumps(results), flush=True)
        # Ends without tearing the windows down; their order of destruction is not part of the measurement.
        os._exit(0)


def child(platform):
    environment = dict(os.environ, QT_QPA_PLATFORM=platform, PYTHONIOENCODING="utf-8",
                       PYTHONFAULTHANDLER="1")
    if platform == "windows":
        environment.pop("QT_QPA_FONTDIR", None)
    done = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--child"], cwd=ROOT, env=environment,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    for line in done.stdout.splitlines():
        if line.startswith("RESULT "):
            return json.loads(line[7:])
    raise RuntimeError(f"Measurement failed with code {done.returncode}:\n{done.stderr[-3000:]}")


def report(runs):
    """One line per step with the run whose longest block is the median."""
    lines = []
    for step in runs[0]:
        ordered = sorted((run[step] for run in runs), key=lambda value: value["longest"])
        middle = ordered[len(ordered) // 2]
        where = ", ".join(f"{name} x{count}" for name, count in middle["where"][:4])
        lines.append(f"{step:22} total {middle['total']:6} ms  longest {middle['longest']:5} ms  "
                     f"(runs {[value['longest'] for value in ordered]})  over {SLOW_MS} ms: {middle['slow']}  "
                     f"where: {where}")
        slowest = ordered[-1]
        if slowest["longest"] > max(100, 2 * middle["longest"]):
            where = ", ".join(f"{name} x{count}" for name, count in slowest["where"][:6])
            lines.append(f"{step:22} slowest run, over {SLOW_MS} ms: {slowest['slow']}  where: {where}")
    return "\n".join(lines)


def default_platform():
    return os.environ.get("SDS_MEASURE_PLATFORM") or ("windows" if sys.platform == "win32" else "offscreen")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        measure()
    runs = [child(default_platform()) for _ in range(max(1, args.repeat))]
    print(report(runs))
    if args.json:
        args.json.write_text(json.dumps(runs, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
