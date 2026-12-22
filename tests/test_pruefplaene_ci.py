"""Task 48: Testlauf plans without NAS on the Windows desktop, at three display scales.

Every plan listed in ``tests/fixtures/pruefplaene/ci-plaene.txt`` runs through
``document_search.testlauf_inprocess.run_plan`` (the runner of ``start.cmd --testlauf``
with ``DemoService``) in its own process per scale, with ``QT_QPA_PLATFORM=windows``
and ``QT_SCALE_FACTOR`` 1, 1.25 and 1.5. The test fails when a step of a report has a
non-empty ``fehler``, when a step is missing or when the run could not start; the
message names plan, scale, step and error.

The reports (``bericht.json``, ``diagnostics.log``, ``probe.log``) stay in
``build/testlauf-berichte/<plan>/skalierung-<scale>``; the CI job ``testlauf-windows``
keeps them as artifact ``testlauf-berichte``.

Runs only on Windows with the ``windows`` platform plugin (``QT_QPA_PLATFORM=windows``
in the environment of the test, as the job sets it). The full test job runs offscreen
and skips it, so its time limit per module is not touched.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PLANS = ROOT / "tests" / "fixtures" / "pruefplaene"
PLAN_LIST = PLANS / "ci-plaene.txt"
REPORTS = ROOT / "build" / "testlauf-berichte"
SCALES = ("1", "1.25", "1.5")
PROCESS_TIMEOUT_S = 12 * 60

# Steps that behave differently in CI than on a desktop of the maintainer, with the reason.
# Key: (plan file, scale or "*", step number). Do not loosen the check instead; see docs/testlauf.md.
# The GitHub Windows runner has a 1024 x 768 desktop (available 1024 x 720; logical 819 x 576 at 125 %,
# 683 x 480 at 150 %), and Set-DisplayResolution does not change it. The snapshot windows are up to
# 1400 x 850 logical pixels; Qt shrinks them to the screen, so wrapped and elided texts, responsive layouts
# and the placement of a restored window change (same finding as LARGE_SCREEN in test_snapshot_desktop.py).
_SMALL = ("CI desktop too small at {scale}: the window is shrunk to {screen} logical pixels, {effect}")
_SPRACHE = "0650-sprache.json"
EXCEPTIONS = {
    (_SPRACHE, "*", 27): "CI desktop too small: the restored main window (680 high) does not fit the 720 "
                         "available pixels with its frame; Windows moves it up (y 63 -> 39 at 100 %), "
                         "draft, search and hits are restored",
    **{(_SPRACHE, "1.25", number): _SMALL.format(scale="125 %", screen="819 x 576", effect=effect)
       for number, effect in (
           (6, "search conditions: related-terms rows lie outside the window"),
           (8, "network dialogs: share paths in ElidedLabel are clipped"),
           (12, "OCR: placement forms lie outside the window"),
           (20, "PDF check: the step card header switches to its narrow layout (same texts, other widget path)"),
           (21, "network dialogs: PathLabel wraps the share path after the backslash"))},
    **{(_SPRACHE, "1.5", number): _SMALL.format(scale="150 %", screen="683 x 480", effect=effect)
       for number, effect in (
           (6, "search conditions: related-terms rows lie outside the window"),
           (8, "network dialogs: share paths in ElidedLabel are clipped"),
           (10, "settings: the link 'Programs and updates' is clipped"),
           (12, "OCR: placement forms lie outside the window, model texts are clipped"),
           (19, "search conditions: the button row switches to its narrow layout (same texts, other widget path)"),
           (20, "PDF check: the step card header switches to its narrow layout (same texts, other widget path)"),
           (21, "network dialogs: PathLabel wraps the share path after the backslash"),
           (25, "OCR: the model section switches to its narrow layout and PathLabel wraps"))},
}


def listed_plans(text=None):
    """Plan file names of ``ci-plaene.txt``: one per line, ``#`` starts a comment."""
    text = PLAN_LIST.read_text(encoding="utf-8") if text is None else text
    names = (line.split("#", 1)[0].strip() for line in text.splitlines())
    return [name for name in names if name]


def report_folder(plan, scale):
    return REPORTS / Path(plan).stem / f"skalierung-{scale}"


def run_probe(plan, scale):
    """Run one plan at one scale in its own process; return the report folder."""
    folder = report_folder(plan, scale)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    environment = dict(os.environ, QT_QPA_PLATFORM="windows", QT_SCALE_FACTOR=scale, PYTHONIOENCODING="utf-8")
    # The fonts of the offscreen runs are not needed; the windows plugin asks the system.
    environment.pop("QT_QPA_FONTDIR", None)
    with (folder / "probe.log").open("wb") as log:
        try:
            subprocess.run([sys.executable, "-m", "tests.pruefplaene_ci_probe", str(PLANS / plan), str(folder), scale],
                           cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
                           timeout=PROCESS_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            log.write(b"\n" + f"probe stopped after {PROCESS_TIMEOUT_S} s".encode() + b"\n")
    return folder


def _short(error):
    if not isinstance(error, dict):
        return str(error)
    return f"{error.get('typ', '')}: {error.get('meldung', '')}".strip(": ")


def findings(plan, scale, steps, report):
    """Readable findings of one report: errors of steps, missing steps, a run that did not start."""
    if report is None:
        return [f"{plan} at scale {scale}: no bericht.json (see probe.log)"]
    found = []
    if report.get("fehler"):
        found.append(f"{plan} at scale {scale}: run did not start: {_short(report['fehler'])}")
    done = {step.get("nummer"): step for step in report.get("schritte", [])}
    for number, planned in enumerate(steps, start=1):
        name = " ".join(str(planned[key]) for key in ("aktion", "fenster") if planned.get(key))
        if (plan, scale, number) in EXCEPTIONS or (plan, "*", number) in EXCEPTIONS:
            continue
        step = done.get(number)
        if step is None:
            found.append(f"{plan} at scale {scale}, step {number} ({name}): missing in the report")
        elif step.get("fehler"):
            found.append(f"{plan} at scale {scale}, step {number} ({name}): {_short(step['fehler'])}")
    # Errors outside the planned steps (e.g. the runner itself, "aktion": "testlauf").
    for number, step in done.items():
        if (not isinstance(number, int) or number > len(steps)) and step.get("fehler"):
            found.append(f"{plan} at scale {scale}, step {number} ({step.get('aktion')}): {_short(step['fehler'])}")
    return found


def _first(values, count=6):
    items = list(values.items() if isinstance(values, dict) else values)
    return items[:count] + ([f"... {len(items) - count} more"] if len(items) > count else [])


def _differences(reference, current, prefix=""):
    """Leaves that differ between two nested text snapshots, as {path: [reference, current]}."""
    if isinstance(reference, dict) and isinstance(current, dict):
        found = {}
        for key in sorted(set(reference) | set(current), key=str):
            found.update(_differences(reference.get(key), current.get(key), f"{prefix}{key} | "))
        return found
    return {} if reference == current else {prefix.rstrip(" |"): [reference, current]}


def step_details(step):
    """What a failed step measured, short enough for the CI log (all values are invented)."""
    values = step.get("messwerte", {})
    if step.get("aktion") == "sprachpruefung":
        clipped = values.get("abgeschnitten_ohne_tooltip", [])
        geometry = values.get("text_geometrie", {})
        return dict(texte_ohne_klammern=_first(values.get("texte_ohne_klammern", {})),
                    abgeschnitten_ohne_tooltip=_first(clipped), ausserhalb=_first(values.get("ausserhalb", [])),
                    text_geometrie=_first({key: geometry[key] for key in clipped if key in geometry}, 3))
    if step.get("aktion") == "textvergleich":
        reference, current = values.get("texte_referenz", {}), values.get("texte_aktuell", {})
        return dict(abweichungen=_first(_differences(reference, current), 8))
    return {key: values.get(key) for key in ("sprache", "geladen", "vorher", "nachher", "wiederhergestellt", "fehler")
            if key in values}


def print_details(plan, scale, report):
    for step in (report or {}).get("schritte", []):
        excepted = (plan, scale, step.get("nummer")) in EXCEPTIONS or (plan, "*", step.get("nummer")) in EXCEPTIONS
        if step.get("fehler") and not excepted:
            text = json.dumps(step_details(step), ensure_ascii=False, default=str)
            print(f"{plan} scale {scale} step {step.get('nummer')} {step.get('aktion')}: {text[:6000]}", flush=True)


def passing_exceptions(plan, scale, report):
    """Excepted steps of this plan and scale that passed: candidates to remove from ``EXCEPTIONS``."""
    done = {step.get("nummer"): step for step in (report or {}).get("schritte", [])}
    return [number for (name, excepted, number) in EXCEPTIONS
            if name == plan and excepted in (scale, "*") and number in done and not done[number].get("fehler")]


def read_report(folder):
    path = folder / "bericht.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def windows_desktop():
    return sys.platform == "win32" and os.environ.get("QT_QPA_PLATFORM", "").split(":", 1)[0] == "windows"


class PlanListTests(unittest.TestCase):
    """Checks of the plan list that run everywhere."""

    def test_list_reads_names_and_skips_comments(self):
        self.assertEqual(listed_plans("# head\n\n0650-sprache.json  # language\n  a.json\n"), ["0650-sprache.json", "a.json"])

    def test_listed_plans_exist_and_need_no_nas(self):
        from document_search.testlauf import load_plan
        from document_search.testlauf_inprocess import nas_actions

        self.assertIn("0650-sprache.json", listed_plans())
        for plan in listed_plans():
            with self.subTest(plan=plan):
                self.assertEqual(nas_actions(load_plan(PLANS / plan)), [])

    def test_exceptions_name_listed_plans_and_give_a_reason(self):
        for (plan, scale, number), reason in EXCEPTIONS.items():
            self.assertIn(plan, listed_plans())
            self.assertIn(scale, (*SCALES, "*"))
            self.assertIsInstance(number, int)
            self.assertTrue(reason.strip())

    def test_findings_name_plan_scale_step_and_error(self):
        steps = [dict(aktion="textvergleich", fenster="ueber"), dict(aktion="sprachneustart", sprache="en")]
        report = dict(schritte=[dict(nummer=1, aktion="textvergleich", fehler=dict(typ="AssertionError", meldung="x"))])
        self.assertEqual(findings("p.json", "1.25", steps, report), [
            "p.json at scale 1.25, step 1 (textvergleich ueber): AssertionError: x",
            "p.json at scale 1.25, step 2 (sprachneustart): missing in the report"])
        self.assertEqual(findings("p.json", "1", steps[:1], dict(schritte=[dict(nummer=1, fehler={})])), [])

    def test_excepted_steps_are_skipped_and_reported_when_they_pass(self):
        steps = [dict(aktion="textvergleich", fenster="ueber"), dict(aktion="sprachneustart")]
        report = dict(schritte=[dict(nummer=1, fehler=dict(typ="AssertionError", meldung="x")), dict(nummer=2)])
        excepted = {("p.json", "1.5", 1): "invented reason", ("p.json", "*", 2): "invented reason"}
        with patch.dict(EXCEPTIONS, excepted):
            self.assertEqual(findings("p.json", "1.5", steps, report), [])
            self.assertEqual(passing_exceptions("p.json", "1.5", report), [2])
            self.assertEqual(findings("p.json", "1", steps, report),
                             ["p.json at scale 1, step 1 (textvergleich ueber): AssertionError: x"])


@unittest.skipUnless(windows_desktop(), "needs Windows with QT_QPA_PLATFORM=windows (CI job testlauf-windows)")
class WindowsPlanTests(unittest.TestCase):
    def test_listed_plans_at_every_scale(self):
        from document_search.testlauf import load_plan

        found = []
        for plan in listed_plans():
            steps = load_plan(PLANS / plan)["schritte"]
            for scale in SCALES:
                started = time.monotonic()
                folder = run_probe(plan, scale)
                report = read_report(folder)
                found.extend(findings(plan, scale, steps, report))
                print_details(plan, scale, report)
                if passing := passing_exceptions(plan, scale, report):
                    print(f"{plan} scale {scale}: excepted steps passed, remove them from EXCEPTIONS: {passing}",
                          flush=True)
                screen = folder / "bildschirm.json"
                print(f"{plan} scale {scale}: {time.monotonic() - started:.0f} s, "
                      f"passed={None if report is None else report.get('bestanden')}, "
                      f"screen={screen.read_text(encoding='utf-8') if screen.is_file() else None}", flush=True)
        self.assertEqual(found, [], "\n" + "\n".join(found))


if __name__ == "__main__":
    unittest.main()
