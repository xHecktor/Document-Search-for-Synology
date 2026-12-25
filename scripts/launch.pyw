"""Console-free desktop starter; update only after the app explicitly requests it."""

import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from document_search import console_process
from document_search.updates import wait_for_exit


def main(argv=None):
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--wait-pid", type=int)
    args, remaining = parser.parse_known_args(argv)
    try:
        if args.wait_pid:
            wait_for_exit(args.wait_pid)
        directory = ROOT / ".cache"
        directory.mkdir(exist_ok=True)
        # A separate log per launch also permits several app windows without conflicts.
        log = directory / f"start-{os.getpid()}.log"
        options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        with log.open("w", encoding="utf-8") as output:
            result = console_process.run([sys.executable, str(ROOT / "scripts/bootstrap.py"), *remaining],purpose="desktop_bootstrap",
                                    cwd=ROOT, stdout=output, stderr=output, **options)
        if result.returncode:
            raise RuntimeError("The start failed. Please run start.cmd to see the error message.\n\n"
                               "Start fehlgeschlagen. Bitte start.cmd ausführen, um die Fehlermeldung zu sehen.")
        log.unlink(missing_ok=True)
        return 0
    except (OSError, RuntimeError) as exc:
        # Shown before the interface exists, so without a translation: English, below it German.
        message = str(exc) if isinstance(exc, RuntimeError) else (
            "The program could not be started. Please run start.cmd.\n\n"
            "Das Programm konnte nicht gestartet werden. Bitte start.cmd ausführen.")
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, "Synology Document Search", 0x10)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
