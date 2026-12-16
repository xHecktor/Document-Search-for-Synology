"""Text snapshots in a used application, as the Testlauf step measures them on a desktop.

Run as its own process (``python -m tests.snapshot_desktop_probe <report.json>``) by
``tests/test_snapshot_desktop.py``. Before the snapshots the process builds what a
running application has when the Testlauf reaches the window steps: an open main
window with a search and invented results, a search filter (extension pdf), ticked
check boxes in the result filters, the region of a German Windows computer and a
stand-in of the Testlauf runner that observes every task like ``Testlauf`` does.
Then it captures the German snapshots ("textvergleich") and measures the pseudo
language ("sprachpruefung") of the named windows and writes one JSON report:
differences from the reference, pseudo defects with their text geometry, and the
task errors the runner stand-in received. Like the Testlauf step, every snapshot
runs in a slot of a running event loop. Every value is invented.
"""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEventLoop, QLocale, QObject, QRect, QSettings, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

# Windows of the Testlauf step: module, capture function, pseudo measurement.
SNAPSHOTS = {
    "hauptfenster": ("testlauf_main_window_texts", "main_window_texts", "measured_main_window"),
    "filterleiste": ("testlauf_filter_bar_texts", "filter_bar_texts", "measured_filter_bar"),
    "suchbedingungen": ("testlauf_search_condition_texts", "search_condition_texts", "measured_search_conditions"),
}
PSEUDO_DEFECTS = ("texte_ohne_klammern", "abgeschnitten_ohne_tooltip", "ausserhalb")
# The region of the computer the findings came from; the CI runners use an English one.
REGION = "de_DE"


class RunnerStandIn(QObject):
    """Observe tasks like ``Testlauf`` and keep what its slots would write to the report."""

    def __init__(self):
        super().__init__()
        from document_search.testlauf_report import RunReport

        self.report = RunReport()
        self._failed_tasks = set()
        self._task_kinds = {}
        self._wired_tasks = set()
        self.session_expired = False

    def errors(self):
        return dict(ausnahmen=list(self.report.data.get("ausnahmen", [])),
                    oberflaechenfehler=list(self.report.data.get("oberflaechenfehler", [])))


def bind_runner_slots():
    """The stand-in uses the real slots of ``Testlauf``, so it receives what the runner receives."""
    from document_search.testlauf import Testlauf

    for name in ("observe_task", "task_exception", "task_failed", "task_completed"):
        setattr(RunnerStandIn, name, getattr(Testlauf, name))


def in_running_loop(function, *args, **kwargs):
    """Call ``function`` from a slot of a running event loop, as the Testlauf runs its steps.

    Objects released with ``deleteLater()`` inside that slot are only deleted when the slot returns;
    the wait loops of a snapshot do not delete them (Qt deletes at the loop level of the call).
    """
    loop = QEventLoop()
    result = {}

    def run():
        try:
            result["value"] = function(*args, **kwargs)
        except BaseException as error:  # handed to the caller below
            result["error"] = error
        finally:
            loop.quit()

    QTimer.singleShot(0, run)
    loop.exec()
    if "error" in result:
        raise result["error"]
    return result["value"]


def used_application(folder):
    """An open main window after a search with a search filter and ticked result filters."""
    from document_search.config.settings import Config, SettingsStore
    from document_search.testlauf_filter_bar_texts import FilterBarService
    from document_search.testlauf_main_window_texts import SnapshotToolCatalog, _wait_for
    from document_search.testlauf_wait import wait_ms
    from document_search.ui.main_window import MainWindow
    from document_search.ui.result_paint_metrics import unmeasured_views

    config = Config(dsm_url="https://nas.example.invalid", username="tester",
                    history_enabled=False, spelling_enabled=False, page_size=50)
    layout = QSettings(str(folder / "layout.ini"), QSettings.Format.IniFormat)
    with unmeasured_views():
        window = MainWindow(config, SettingsStore(folder / "settings.json"), service=FilterBarService(config),
                            demo=True, layout_settings=layout, tool_catalog=SnapshotToolCatalog(),
                            initial_screen_area=QRect(0, 0, 1200, 800))
    window.resize(1200, 800)
    window.show()
    window.filter_button.setChecked(True)
    window.search_input.setText("synthetic")
    window.start_search()
    _wait_for(lambda: not window.jobs and not window.search_running(), "used search")
    window.nas_filters.set_conditions([dict(field="SYNOMDExtension", operator="exact", value="pdf", end="")])
    window.prepare_query()
    panel = window.filters
    panel.extension_choices.checkboxes["pdf"].click()
    panel.categories.checkboxes["documents"].click()
    window.chip_bar.open_picker()
    wait_ms(50)
    window.chip_bar.field_menu.hide()
    # The load report of the search goes out after a quiet second (search_load.QUIET_S).
    wait_ms(1300)
    return window


def _differences(expected, actual):
    result = {}
    for state in sorted(set(expected) | set(actual)):
        before, after = expected.get(state) or {}, actual.get(state) or {}
        changed = {key: [before.get(key), after.get(key)] for key in sorted(set(before) | set(after))
                   if before.get(key) != after.get(key)}
        if changed:
            result[state] = dict(count=len(changed), first=dict(list(changed.items())[:8]))
    return result


def measure(windows=tuple(SNAPSHOTS), *, region=REGION, used=True):
    from importlib import import_module
    from tempfile import TemporaryDirectory

    from document_search import i18n
    from document_search.testlauf_wait import wait_ms
    from document_search.ui.theme import apply_application_style
    from document_search.ui.workers import TASK_EVENTS

    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    if region:
        QLocale.setDefault(QLocale(region))
    bind_runner_slots()
    screen = app.primaryScreen()
    area = screen.availableGeometry()
    report = dict(platform=app.platformName(), region=QLocale().name(), scale=os.environ.get("QT_SCALE_FACTOR", "1"),
                  screen=[area.width(), area.height()], device_pixel_ratio=screen.devicePixelRatio(), windows={})
    with TemporaryDirectory() as directory:
        window = used_application(Path(directory)) if used else None
        try:
            for name in windows:
                module_name, capture_name, measure_name = SNAPSHOTS[name]
                module = import_module(f"document_search.{module_name}")
                # A fresh runner per window: the runner wires each task identifier once, and the small
                # identifiers of snapshot windows repeat from one snapshot to the next.
                runner = RunnerStandIn()
                TASK_EVENTS.created.connect(runner.observe_task)
                before = runner.errors()
                with i18n.using_language(app, "de"):
                    actual = in_running_loop(getattr(module, capture_name))
                with i18n.using_language(app, "pseudo"):
                    pseudo = in_running_loop(getattr(module, measure_name))
                wait_ms(300)
                TASK_EVENTS.created.disconnect(runner.observe_task)
                after = runner.errors()
                report["windows"][name] = dict(
                    textvergleich=_differences(module.german_reference(), actual),
                    sprachpruefung={key: pseudo[key] for key in PSEUDO_DEFECTS if pseudo[key]},
                    text_geometrie=pseudo["text_geometrie"],
                    ausnahmen=after["ausnahmen"][len(before["ausnahmen"]):],
                    oberflaechenfehler=after["oberflaechenfehler"][len(before["oberflaechenfehler"]):],
                )
        finally:
            if window is not None:
                window.close()
                wait_ms(200)
                window.deleteLater()
                wait_ms(0)
    return report


def main(argv):
    target = Path(argv[1])
    windows = tuple(argv[2:]) or ("hauptfenster", "filterleiste", "suchbedingungen")
    QApplication.instance() or QApplication([])
    report = measure(windows)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
