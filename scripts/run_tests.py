"""Unit-test runner with GitHub annotations for failures, including offline logs."""

import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# The application always runs with Fusion (theme.apply_application_style).
# Without this, Qt tests on Windows would measure the native windows11 style,
# whose larger paddings no user ever sees, and fail on layout widths.
os.environ.setdefault("QT_STYLE_OVERRIDE", "Fusion")


def observed_ci_run():
    """Surface interpreter/Qt crashes through Checks when Actions log hosts are blocked."""
    import subprocess
    from collections import deque

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    environment = os.environ.copy()
    environment["SDS_TEST_CHILD"] = "1"
    environment["PYTHONUNBUFFERED"] = "1"
    child = subprocess.Popen(
        [sys.executable, "-X", "faulthandler", str(Path(__file__).resolve())],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
    )
    tail = deque(maxlen=60)
    for line in child.stdout:
        print(line, end="", flush=True)
        tail.append(line[-2000:])
    child.stdout.close()
    code = child.wait()
    if code:
        # CI fixtures are synthetic. Never use this capture for live DSM tests.
        message = f"Test subprocess exit code: {code}\n" + "".join(tail)[-3000:]
        message = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error title=Testprozess beendet::{message}", flush=True)
    return 1 if code else 0


def annotation(test, failure):
    message = (
        failure[-3000:].replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    )
    title = (
        str(test)
        .replace("%", "%25")
        .replace(",", "%2C")
        .replace("\r", "")
        .replace("\n", "")
    )
    print(f"::error title={title}::{message}", flush=True)


class ImmediateResult(unittest.TextTestResult):
    def addFailure(self, test, error):
        super().addFailure(test, error)
        annotation(test, self.failures[-1][1])

    def addError(self, test, error):
        super().addError(test, error)
        annotation(test, self.errors[-1][1])


def main():
    if (
        os.environ.get("GITHUB_ACTIONS") == "true"
        and os.environ.get("SDS_TEST_CHILD") != "1"
    ):
        return observed_ci_run()
    if os.environ.get("GITHUB_ACTIONS") == "true":
        # Windows pipes may default to a legacy code page. German Qt labels and
        # diagnostic symbols must survive both log output and check annotations.
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")
    # Teil S4: Fenstertests laden keine Wortlisten aus dem Netz (Rechner mit LibreOffice).
    os.environ.setdefault("SDS_WORDLISTS_OFFLINE", "1")
    from PySide6.QtWidgets import QApplication
    from acceptance_fonts import configure_application
    app=QApplication.instance() or QApplication([])
    configure_application(app)
    suite = unittest.defaultTestLoader.discover(
        str(ROOT / "tests"),
        pattern=os.environ.get("SDS_TEST_PATTERN", "test*.py"),
        top_level_dir=str(ROOT),
    )
    result = unittest.TextTestRunner(
        verbosity=2,
        resultclass=(
            ImmediateResult
            if os.environ.get("GITHUB_ACTIONS") == "true"
            else unittest.TextTestResult
        ),
    ).run(suite)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as stream:
                stream.write(
                    f"Unit tests: {result.testsRun}; failures: {len(result.failures)}; "
                    f"errors: {len(result.errors)}; skipped: {len(result.skipped)}.\n"
                )
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
