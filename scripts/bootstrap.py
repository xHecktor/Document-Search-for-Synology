"""Start from a Git checkout, update safely, and refresh hash-locked dependencies."""

import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from document_search import console_process, splash
from document_search.config import legacy_names


class SetupError(Exception):
    """Error before the interface exists: English, below it the same message in German."""

    def __init__(self, english, german):
        super().__init__(f"{english}\n{german}")


def announce(english, german):
    """Texts before the interface have no translation: English first, German below."""
    print(f"{english}\n{german}", flush=True)


def run_process(*args, **kwargs):
    return console_process.run(*args,purpose="checkout_bootstrap",**kwargs)


def _git(root, *args):
    environment = os.environ.copy()
    # Use Git Credential Manager; never ask for a token in a console fallback.
    environment["GIT_TERMINAL_PROMPT"] = "0"
    return run_process(["git", *args], cwd=root, env=environment,
                          capture_output=True, text=True, timeout=30)


def update_checkout(root):
    """Return status without destroying local work or exposing Git error payloads."""
    if not (root / ".git").exists() or shutil.which("git") is None:
        announce("No Git checkout or Git is missing: using the existing version.",
                 "Kein Git-Checkout oder Git fehlt: vorhandene Version wird verwendet.")
        return "unavailable"
    try:
        branch = _git(root, "branch", "--show-current")
        if branch.returncode or branch.stdout.strip() != "main":
            announce("Automatic updates only on main; using the existing version.",
                     "Automatisches Update nur auf main; vorhandene Version wird verwendet.")
            return "branch"
        upstream = _git(root, "rev-parse", "--abbrev-ref", "@{upstream}")
        if upstream.returncode or upstream.stdout.strip() != "origin/main":
            announce("main does not track origin/main; using the existing version.",
                     "main verfolgt nicht origin/main; vorhandene Version wird verwendet.")
            return "upstream"
        status = _git(root, "status", "--porcelain", "--untracked-files=no")
        if status.returncode or status.stdout.strip():
            announce("Local changes found: automatic update skipped.",
                     "Lokale Änderungen gefunden: automatisches Update ausgelassen.")
            return "modified"
        before = _git(root, "rev-parse", "HEAD").stdout.strip()
        if _git(root, "fetch", "--quiet", "origin", "main").returncode:
            announce("Cannot reach the GitHub update. Using the existing version.",
                     "GitHub-Update nicht erreichbar. Vorhandene Version wird verwendet.")
            return "offline"
        if _git(root, "merge", "--ff-only", "--no-edit", "--no-overwrite-ignore", "FETCH_HEAD").returncode:
            announce("The update cannot be applied safely; using the existing version.",
                     "Update kann nicht sicher übernommen werden; vorhandene Version wird verwendet.")
            return "diverged"
        after = _git(root, "rev-parse", "HEAD").stdout.strip()
        if before == after:
            announce("The version is up to date.",
                     "Die Version ist aktuell.")
            return "current"
        announce("Update from GitHub installed.",
                 "Update von GitHub installiert.")
        return "updated"
    except (OSError, subprocess.SubprocessError):
        announce("The GitHub update is not available. Using the existing version.",
                 "GitHub-Update nicht verfügbar. Vorhandene Version wird verwendet.")
        return "offline"


def install_push_hook(root):
    """Activate the privacy check before every push (scripts/hooks/pre-push) unless hooks are set otherwise."""
    if not (root / ".git").exists() or not (root / "scripts" / "hooks" / "pre-push").is_file() or shutil.which("git") is None:
        return False
    try:
        if _git(root, "config", "--get", "core.hooksPath").stdout.strip():
            return False
        return _git(root, "config", "core.hooksPath", "scripts/hooks").returncode == 0
    except Exception:  # best effort: a missing hook must never block the start
        return False


@contextmanager
def setup_lock(root):
    directory = root / ".cache"
    directory.mkdir(exist_ok=True)
    with (directory / "bootstrap.lock").open("a+b") as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SetupError("Another start or an update is already running. Please wait a moment.",
                             "Ein anderer Start oder ein Update läuft bereits. Bitte kurz warten.") from None
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def prepare_environment(root, *, updated=False):
    environment = root / ".venv"
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        announce("Setting up the Python environment …",
                 "Python-Umgebung wird eingerichtet …")
        if run_process([sys.executable, "-m", "venv", str(environment)], cwd=root).returncode:
            raise SetupError("The Python environment could not be created.",
                             "Die Python-Umgebung konnte nicht erstellt werden.")
    lock = root / "requirements.lock"
    checksum = hashlib.sha256(lock.read_bytes()).hexdigest()
    marker = environment / ".dependency-lock.sha256"
    previous = marker.read_text(encoding="ascii").strip() if marker.exists() else ""
    if previous != checksum:
        announce("Installing or updating the required Python packages …",
                 "Benötigte Python-Pakete werden installiert bzw. aktualisiert …")
        result = run_process([str(python), "-m", "pip", "install", "--disable-pip-version-check",
                                 "--require-hashes", "-r", str(lock)], cwd=root)
        if result.returncode:
            raise SetupError("Package installation failed. Check the internet access, close other program windows and start again.",
                             "Paketinstallation fehlgeschlagen. Internetzugang prüfen, andere Programmfenster schließen und erneut starten.")
        marker.write_text(checksum + "\n", encoding="ascii")
    probe = run_process([str(python), "-c", "from PySide6.QtWidgets import QApplication"],
                           cwd=root, capture_output=True)
    if probe.returncode:
        marker.unlink(missing_ok=True)
        raise SetupError("The Qt packages could not be loaded. Please start again to check them.",
                         "Die Qt-Pakete konnten nicht geladen werden. Bitte erneut starten, um sie zu prüfen.")
    if updated or previous != checksum:
        precompile(root, python)
    return python


def environment_python(root):
    return root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def environment_ready(root):
    """The environment exists (.venv with PySide6) and pip does not have to run."""
    environment = root / ".venv"
    if not environment_python(root).exists():
        return False
    packages = ([environment / "Lib" / "site-packages"] if os.name == "nt"
                else list(environment.glob("lib/python3*/site-packages")))
    if not any((folder / "PySide6").is_dir() for folder in packages):
        return False
    marker = environment / ".dependency-lock.sha256"
    try:
        checksum = hashlib.sha256((root / "requirements.lock").read_bytes()).hexdigest()
        return marker.read_text(encoding="ascii").strip() == checksum
    except OSError:
        return False


def open_start_screen(root, args, application_args):
    """Splash screen before update and environment, only if the environment already exists (else console)."""
    if args.prepare_only or not splash.wanted(application_args) or not environment_ready(root):
        return None
    python = environment_python(root)
    if python.with_name("pythonw.exe").exists():
        python = python.with_name("pythonw.exe")
    channel = splash.start_splash(splash.settings_folder(application_args), executable=str(python))
    if channel is not None:
        channel.send(f"pid {os.getpid()}\n")
        channel.step("update" if args.update and not args.no_update else "load")
    return channel


def precompile(root, python):
    targets = [name for name in ('main.py', 'document_search', 'scripts') if (root / name).exists()]
    if not targets:
        return
    try:
        result = run_process([str(python), "-m", "compileall", "-q", *targets],
                             cwd=root, capture_output=True, text=True)
        if result.returncode == 0:
            return
        details = (result.stderr or result.stdout or '').strip()
        message = f'compileall reports exit code {result.returncode}. {details}'
    except (OSError, subprocess.SubprocessError) as error:
        message = f'compileall could not be run ({type(error).__name__}).'
    try:
        log = root / '.cache' / 'bootstrap.log'
        log.parent.mkdir(exist_ok=True)
        with log.open('a', encoding='utf-8') as output:
            output.write(message + '\n')
    except OSError:
        pass


def absolute_test_paths(arguments, invocation_directory):
    """Resolve CLI files before main.py changes its working directory."""
    plans, reports = ('--test-run', legacy_names.TEST_RUN_OPTION), ('--report', legacy_names.REPORT_OPTION)
    result, option = [], None
    for argument in arguments:
        if argument in (*plans, *reports):
            option = argument
            result.append(argument)
        elif argument.startswith(tuple(name + '=' for name in (*plans, *reports))):
            key, value = argument.split('=', 1)
            result.append(key + '=' + str((invocation_directory / value).resolve()))
            option = key if key in plans else None
        elif option and not argument.startswith('-'):
            result.append(str((invocation_directory / argument).resolve()))
            if option in reports:
                option = None
        else:
            result.append(argument)
            option = None
    return result


def main(argv=None):
    started = perf_counter()
    parser = argparse.ArgumentParser(description="Install, update and start Document Search for Synology")
    parser.add_argument("--no-update", action="store_true", help="start the existing version (default)")
    parser.add_argument("--update", action="store_true", help="install a requested GitHub update before the start")
    parser.add_argument("--prepare-only", action="store_true", help="only install/update, open no program window")
    args, application_args = parser.parse_known_args(argv)
    application_args = absolute_test_paths(application_args, Path.cwd())
    if not (3, 10) <= sys.version_info < (3, 15):
        announce("Python 3.10 to 3.14 is required. Recommended: Python 3.12 (64 bit).",
                 "Python 3.10 bis 3.14 ist erforderlich. Empfohlen: Python 3.12 (64 Bit).")
        return 1
    channel = None
    try:
        with setup_lock(ROOT):
            install_push_hook(ROOT)
            channel = open_start_screen(ROOT, args, application_args)
            updated = False
            if args.update and not args.no_update:
                # Signs of life while git is running (the time limit in _git stays).
                with splash.alive_during(channel):
                    status = update_checkout(ROOT)
                updated = status == "updated"
                if status not in {"current", "updated"}:
                    raise SetupError("The update could not be installed safely. The existing version is kept; start again with start.cmd.",
                                     "Update konnte nicht sicher installiert werden. Vorhandene Version bleibt erhalten; mit start.cmd erneut starten.")
                if channel is not None and not environment_ready(ROOT):
                    # pip is about to replace packages that the splash screen has loaded (locked on Windows):
                    # close the splash screen; main.py starts its own after the installation.
                    channel.done()
                    channel = None
                elif channel is not None:
                    channel.step("load")
            with splash.alive_during(channel):  # likewise during pip and the Qt probe
                python = prepare_environment(ROOT, updated=updated)
        if args.prepare_only:
            announce("Installation and update are ready.",
                     "Installation und Update sind bereit.")
            return 0
        announce("Starting Document Search for Synology …",
                 "Document Search for Synology wird gestartet …")
        test_run = any(arg.partition("=")[0] in ("--test-run", legacy_names.TEST_RUN_OPTION) for arg in application_args)
        # --measure-start writes measurements to stdout and therefore needs python.exe, like --test-run.
        console = test_run or "--measure-start" in application_args
        if os.name == "nt" and not console and python.with_name("pythonw.exe").exists():
            python = python.with_name("pythonw.exe")
        options = {}
        if channel is not None:
            inherited, options = channel.hand_over()
            environment = {**os.environ, **inherited}
            environment[splash.ENV_BOOTSTRAP_MS] = str(round((perf_counter() - started) * 1000))
            options["env"] = environment
        return run_process([str(python), str(ROOT / "main.py"), *application_args], cwd=ROOT, gui=console,
                           **options).returncode
    except SetupError as exc:
        print("Error / Fehler:", str(exc), sep="\n")
        return 1
    except (OSError, subprocess.SubprocessError):
        announce("Installation or start failed. Check the write permissions and the Python installation.",
                 "Installation oder Start fehlgeschlagen. Schreibrechte und Python-Installation prüfen.")
        return 1
    finally:
        if channel is not None:
            channel.done()


if __name__ == "__main__":
    raise SystemExit(main())
