"""One Testlauf plan without NAS at one display scale, in a process of its own.

Run as ``python -m tests.pruefplaene_ci_probe <plan.json> <report folder> <scale>`` by
``tests/test_pruefplaene_ci.py`` and ``tests/test_testlauf_inprocess.py``. Qt reads
``QT_SCALE_FACTOR`` once per process, so every scale needs its own process. The exit
code is the one of the Testlauf.
"""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(argv):
    plan, report, scale = argv
    import json

    from document_search.testlauf_inprocess import run_plan

    code = run_plan(plan, report, scale=scale)
    from PySide6.QtGui import QGuiApplication

    screen = QGuiApplication.primaryScreen()
    if screen is not None:
        area = screen.availableGeometry()
        size = screen.size()
        (Path(report) / "bildschirm.json").write_text(json.dumps(dict(
            plattform=QGuiApplication.platformName(), logisch=[size.width(), size.height()],
            verfuegbar=[area.x(), area.y(), area.width(), area.height()],
            pixelverhaeltnis=screen.devicePixelRatio())), encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
