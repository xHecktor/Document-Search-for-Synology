"""Run a Testlauf plan without NAS inside the calling process, for tests only (task 48).

``run_plan`` runs one plan whose steps need no NAS (``sprachpruefung``,
``textvergleich``, ``sprachneustart``, ``zeichnen``) through the same runner as
``start.cmd --testlauf``: ``run_cli`` builds the main window with ``DemoService``
and the ``Testlauf`` runner writes ``bericht.json`` into the report folder; the
diagnosis events of the run go to ``diagnostics.log`` in the same folder.

It has no command-line switch, no environment variable and no other way in from
outside: ``main.py`` does not import it, and the frozen application refuses it.
The consent of ``run_cli`` is unchanged. Inside ``run_plan`` the on-screen
question is answered with yes, which is only allowed because the plan is
checked first: a plan with a single step that needs the NAS is refused before
anything starts, and the configuration has no account.

Isolation as in ``snapshot_isolation.isolated()``: the profile folders, the
program folders and ``PATH`` point to an empty temporary folder, the settings
file lies there, the layout stores of the kit and of earlier versions are files
of that folder, and the Windows registry and the network are refused. Nothing is
written into the profile of the computer; everything is as before afterwards.
"""

from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import sys
import tempfile

OFFLINE_ACTIONS = frozenset({"zeichnen", "sprachpruefung", "textvergleich", "sprachneustart"})


def nas_actions(plan):
    """Actions of the plan that need a NAS, sorted; empty for a plan ``run_plan`` accepts."""
    return sorted({step["aktion"] for step in plan["schritte"]} - OFFLINE_ACTIONS)


def _scale_text(scale):
    text = format(float(scale), "g")
    if float(text) <= 0:
        raise ValueError(f"Scale must be positive: {scale!r}")
    return text


def _application(scale):
    """The Testlauf application of this process, created with ``QT_SCALE_FACTOR`` set to ``scale``."""
    from PySide6.QtWidgets import QApplication

    wanted = _scale_text(scale)
    app = QApplication.instance()
    if app is not None:
        current = os.environ.get("QT_SCALE_FACTOR", "1")
        if _scale_text(current) != wanted:
            raise RuntimeError(f"The application of this process runs with scale {current}, not {wanted}; "
                               "run each scale in its own process.")
        return app
    os.environ["QT_SCALE_FACTOR"] = wanted
    # As main.py prepares a --testlauf start.
    from PySide6.QtGui import QIcon

    from . import __version__
    from .ui.photo_map_web import initialize_webview
    from .ui.result_paint_metrics import enable_measurement
    from .ui.splitter_metrics import TestlaufApplication
    from .ui.theme import apply_application_style

    enable_measurement()
    initialize_webview()
    app = TestlaufApplication(sys.argv[:1])
    apply_application_style(app)
    app.setApplicationName("Synology-Document-Search")
    app.setOrganizationName("SynologyDocumentSearch")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parents[1] / "Images" / "app.png")))
    return app


@contextmanager
def _diagnostics(folder):
    from . import diagnostics

    logger = diagnostics.LOGGER
    saved_handlers, saved_level = list(logger.handlers), logger.level
    for handler in saved_handlers:
        logger.removeHandler(handler)
    diagnostics.configure(folder)
    try:
        yield
    finally:
        diagnostics.shutdown()
        for handler in saved_handlers:
            logger.addHandler(handler)
        logger.setLevel(saved_level)


@contextmanager
def _confirmed():
    """Answer the consent question of ``run_cli`` with yes for this call only."""
    from .ui import testlauf_consent

    saved = testlauf_consent.ask_permission
    testlauf_consent.ask_permission = lambda parent=None: True
    try:
        yield
    finally:
        testlauf_consent.ask_permission = saved


def run_plan(plan_path, report_dir, *, scale):
    """Run the NAS-free plan ``plan_path`` and write its report to ``report_dir``; return the exit code.

    ``scale`` is the ``QT_SCALE_FACTOR`` of the process. Qt reads it once, when the application is
    created, so one process can only run one scale.
    """
    if getattr(sys, "frozen", False):
        raise RuntimeError("run_plan is only available in tests.")
    from .config.settings import Config, SettingsStore
    from .snapshot_isolation import _environment, _layout_stores, _no_network, _no_registry
    from .testlauf import load_plan, run_cli

    plan_path, report_dir = Path(plan_path).resolve(), Path(report_dir).resolve()
    needs_nas = nas_actions(load_plan(plan_path))
    if needs_nas:
        raise ValueError(f"{plan_path.name} needs a NAS ({', '.join(needs_nas)}); run_plan runs only plans "
                         f"with the actions {', '.join(sorted(OFFLINE_ACTIONS))}.")
    app = _application(scale)
    report_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sds-testlauf-ci-", ignore_cleanup_errors=True) as directory, \
            ExitStack() as stack:
        root = Path(directory)
        stack.enter_context(_environment(root))
        stack.enter_context(_layout_stores(root))
        stack.enter_context(_no_registry())
        stack.enter_context(_no_network())
        stack.enter_context(_diagnostics(report_dir))
        stack.enter_context(_confirmed())
        store = SettingsStore(root / "profile" / "local" / "SynologyDocumentSearch" / "settings.json")
        config = Config(testlauf_enabled=True, history_enabled=False, spelling_enabled=False)
        return run_cli(app, config, store, plan_path, report_dir)
