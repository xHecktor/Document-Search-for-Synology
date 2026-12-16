"""Text snapshots on the real Windows desktop, inside a used application.

The Testlauf steps "textvergleich" and "sprachpruefung" run in the running
application of the maintainer: main window open, searched and filtered before,
German Windows region, Windows font rendering (DirectWrite, Segoe UI). The CI
tests otherwise run with ``QT_QPA_PLATFORM=offscreen``. This test starts its own
process with the real ``windows`` platform plugin (the GitHub Windows runner has
a desktop session), builds the used application there and measures the filter
bar, the search conditions and the main window (``tests/snapshot_desktop_probe.py``).
It prints the differences and the text geometry and fails on any of them, on a
pseudo defect or on a task error that reached the Testlauf runner. Skipped
outside Windows.
"""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
# Display scales of the process and the windows measured with each: 100 % with every window, 150 %
# with the windows of the Hint finding (125 % gave the same 303 and 6 findings before the fix; one
# scaled probe keeps the module well within its time limit).
SCALES = {"1": ("hauptfenster", "filterleiste", "suchbedingungen"),
          "1.5": ("filterleiste", "suchbedingungen")}


def run_probe(scale, windows, directory):
    report = Path(directory) / f"report-{scale}.json"
    environment = dict(os.environ, QT_QPA_PLATFORM="windows", QT_SCALE_FACTOR=scale, PYTHONIOENCODING="utf-8")
    # The fonts of the offscreen runs are not needed; the windows plugin asks the system.
    environment.pop("QT_QPA_FONTDIR", None)
    completed = subprocess.run([sys.executable, "-m", "tests.snapshot_desktop_probe", str(report), *windows],
                               cwd=ROOT, env=environment, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=150)
    if completed.returncode or not report.is_file():
        raise AssertionError(f"probe ended with {completed.returncode}:\n{completed.stderr[-3000:]}")
    return json.loads(report.read_text(encoding="utf-8"))


# The snapshot windows are up to 1400 x 850 logical pixels. On a smaller logical screen (the runner has
# 1024 x 768 physical pixels, so 819 x 614 at 125 %) Qt shrinks them to the screen: parts lie outside the
# window and wrapped texts change. Those results say nothing about the computer of the findings.
LARGE_SCREEN = (1400, 900)


def _summary(geometry):
    """How many clipped texts share the same measurement, with one example each."""
    groups = {}
    for key, value in geometry.items():
        shape = (value["branch"], value["height"], value["needed_height"], value["font_height"],
                 value.get("font_height_exact"), value.get("size_hint_height"))
        entry = groups.setdefault(shape, dict(count=0, example=key, geometry=value))
        entry["count"] += 1
    return list(groups.values())


def findings(report):
    """Differences, pseudo defects with their geometry and task errors, per window."""
    large = all(have >= need for have, need in zip(report["screen"], LARGE_SCREEN))
    result = {}
    for name, window in report["windows"].items():
        found = {}
        if window["textvergleich"] and large:
            found["textvergleich"] = window["textvergleich"]
        defects = {key: value for key, value in window["sprachpruefung"].items()
                   if large or key != "ausserhalb"}
        if defects:
            clipped = defects.get("abgeschnitten_ohne_tooltip", [])
            found["sprachpruefung"] = dict(defects, text_geometrie=_summary(
                {key: window["text_geometrie"][key] for key in clipped if key in window["text_geometrie"]}))
        for key in ("ausnahmen", "oberflaechenfehler"):
            if window[key]:
                found[key] = [{field: value for field, value in error.items() if field != "traceback"}
                              for error in window[key]]
        if found:
            result[name] = found
    return result


@unittest.skipUnless(sys.platform == "win32", "needs the Windows platform plugin and a desktop session")
class DesktopSnapshotTests(unittest.TestCase):
    maxDiff = None

    def test_snapshots_in_a_used_application_on_the_windows_desktop(self):
        with TemporaryDirectory() as directory:
            for scale, windows in SCALES.items():
                with self.subTest(scale=scale):
                    report = run_probe(scale, windows, directory)
                    found = findings(report)
                    print(json.dumps(dict(platform=report["platform"], region=report["region"], scale=scale,
                                          screen=report["screen"], ratio=report["device_pixel_ratio"],
                                          findings=found), ensure_ascii=False, indent=1), flush=True)
                    self.assertEqual(report["platform"], "windows")
                    self.assertEqual(found, {})


if __name__ == "__main__":
    unittest.main()
