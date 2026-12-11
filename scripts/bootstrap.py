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
from document_search import console_process, startbild


class SetupError(Exception):
    pass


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
        print("Kein Git-Checkout oder Git fehlt: vorhandene Version wird verwendet.", flush=True)
        return "unavailable"
    try:
        branch = _git(root, "branch", "--show-current")
        if branch.returncode or branch.stdout.strip() != "main":
            print("Automatisches Update nur auf main; vorhandene Version wird verwendet.", flush=True)
            return "branch"
        upstream = _git(root, "rev-parse", "--abbrev-ref", "@{upstream}")
        if upstream.returncode or upstream.stdout.strip() != "origin/main":
            print("main verfolgt nicht origin/main; vorhandene Version wird verwendet.", flush=True)
            return "upstream"
        status = _git(root, "status", "--porcelain", "--untracked-files=no")
        if status.returncode or status.stdout.strip():
            print("Lokale Änderungen gefunden: automatisches Update ausgelassen.", flush=True)
            return "modified"
        before = _git(root, "rev-parse", "HEAD").stdout.strip()
        if _git(root, "fetch", "--quiet", "origin", "main").returncode:
            print("GitHub-Update nicht erreichbar. Vorhandene Version wird verwendet.", flush=True)
            return "offline"
        if _git(root, "merge", "--ff-only", "--no-edit", "--no-overwrite-ignore", "FETCH_HEAD").returncode:
            print("Update kann nicht sicher übernommen werden; vorhandene Version wird verwendet.", flush=True)
            return "diverged"
        after = _git(root, "rev-parse", "HEAD").stdout.strip()
        if before == after:
            print("Die Version ist aktuell.", flush=True)
            return "current"
        print("Update von GitHub installiert.", flush=True)
        return "updated"
    except (OSError, subprocess.SubprocessError):
        print("GitHub-Update nicht verfügbar. Vorhandene Version wird verwendet.", flush=True)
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
            raise SetupError("Ein anderer Start oder ein Update läuft bereits. Bitte kurz warten.") from None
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
        print("Python-Umgebung wird eingerichtet …", flush=True)
        if run_process([sys.executable, "-m", "venv", str(environment)], cwd=root).returncode:
            raise SetupError("Die Python-Umgebung konnte nicht erstellt werden.")
    lock = root / "requirements.lock"
    checksum = hashlib.sha256(lock.read_bytes()).hexdigest()
    marker = environment / ".dependency-lock.sha256"
    previous = marker.read_text(encoding="ascii").strip() if marker.exists() else ""
    if previous != checksum:
        print("Benötigte Python-Pakete werden installiert bzw. aktualisiert …", flush=True)
        result = run_process([str(python), "-m", "pip", "install", "--disable-pip-version-check",
                                 "--require-hashes", "-r", str(lock)], cwd=root)
        if result.returncode:
            raise SetupError("Paketinstallation fehlgeschlagen. Internetzugang prüfen, andere Programmfenster schließen und erneut starten.")
        marker.write_text(checksum + "\n", encoding="ascii")
    probe = run_process([str(python), "-c", "from PySide6.QtWidgets import QApplication"],
                           cwd=root, capture_output=True)
    if probe.returncode:
        marker.unlink(missing_ok=True)
        raise SetupError("Die Qt-Pakete konnten nicht geladen werden. Bitte erneut starten, um sie zu prüfen.")
    if updated or previous != checksum:
        precompile(root, python)
    return python


def environment_python(root):
    return root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def environment_ready(root):
    """Auftrag 42 Q-c: Umgebung besteht (.venv mit PySide6) und pip muss nicht laufen."""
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
    """Startbild vor Update und Umgebung, nur wenn die Umgebung schon besteht (sonst Konsole)."""
    if args.prepare_only or not startbild.gewuenscht(application_args) or not environment_ready(root):
        return None
    python = environment_python(root)
    if python.with_name("pythonw.exe").exists():
        python = python.with_name("pythonw.exe")
    channel = startbild.starten(startbild.einstellungsordner(application_args), executable=str(python))
    if channel is not None:
        channel.senden(f"pid {os.getpid()}\n")
        channel.schritt("update" if args.update and not args.no_update else "laden")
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
        message = f'compileall meldet Exitcode {result.returncode}. {details}'
    except (OSError, subprocess.SubprocessError) as error:
        message = f'compileall konnte nicht ausgeführt werden ({type(error).__name__}).'
    try:
        log = root / '.cache' / 'bootstrap.log'
        log.parent.mkdir(exist_ok=True)
        with log.open('a', encoding='utf-8') as output:
            output.write(message + '\n')
    except OSError:
        pass


def absolute_test_paths(arguments, invocation_directory):
    """Resolve CLI files before main.py changes its working directory."""
    result, option = [], None
    for argument in arguments:
        if argument in {'--testlauf', '--bericht'}:
            option = argument
            result.append(argument)
        elif argument.startswith(('--testlauf=', '--bericht=')):
            key, value = argument.split('=', 1)
            result.append(key + '=' + str((invocation_directory / value).resolve()))
            option = key if key == '--testlauf' else None
        elif option and not argument.startswith('-'):
            result.append(str((invocation_directory / argument).resolve()))
            if option == '--bericht':
                option = None
        else:
            result.append(argument)
            option = None
    return result


def main(argv=None):
    started = perf_counter()
    parser = argparse.ArgumentParser(description="Document Search for Synology installieren, aktualisieren und starten")
    parser.add_argument("--no-update", action="store_true", help="Vorhandene Version starten (Standard)")
    parser.add_argument("--update", action="store_true", help="Ein angefordertes GitHub-Update vor dem Start installieren")
    parser.add_argument("--prepare-only", action="store_true", help="Nur installieren/aktualisieren, kein Programmfenster öffnen")
    args, application_args = parser.parse_known_args(argv)
    application_args = absolute_test_paths(application_args, Path.cwd())
    if not (3, 10) <= sys.version_info < (3, 15):
        print("Python 3.10 bis 3.14 ist erforderlich. Empfohlen: Python 3.12 (64 Bit).")
        return 1
    channel = None
    try:
        with setup_lock(ROOT):
            install_push_hook(ROOT)
            channel = open_start_screen(ROOT, args, application_args)
            updated = False
            if args.update and not args.no_update:
                # Runde Q-c1 (3): Lebenszeichen, solange git läuft (Zeitgrenze in _git bleibt).
                with startbild.lebend(channel):
                    status = update_checkout(ROOT)
                updated = status == "updated"
                if status not in {"current", "updated"}:
                    raise SetupError("Update konnte nicht sicher installiert werden. Vorhandene Version bleibt erhalten; mit start.cmd erneut starten.")
                if channel is not None and not environment_ready(ROOT):
                    # pip ersetzt gleich Pakete, die das Startbild geladen hat (unter Windows gesperrt):
                    # Startbild schließen; main.py startet nach der Installation ein eigenes.
                    channel.fertig()
                    channel = None
                elif channel is not None:
                    channel.schritt("laden")
            with startbild.lebend(channel):  # Runde Q-c1 (3): ebenso während pip und Qt-Probe
                python = prepare_environment(ROOT, updated=updated)
        if args.prepare_only:
            print("Installation und Update sind bereit.")
            return 0
        print("Document Search for Synology wird gestartet …", flush=True)
        testlauf = any(arg == "--testlauf" or arg.startswith("--testlauf=") for arg in application_args)
        # Runde Q-c3 (1): --startmessung schreibt Messzeilen auf stdout; dafür wie --testlauf python.exe.
        konsole = testlauf or "--startmessung" in application_args
        if os.name == "nt" and not konsole and python.with_name("pythonw.exe").exists():
            python = python.with_name("pythonw.exe")
        options = {}
        if channel is not None:
            inherited, options = channel.weitergeben()
            environment = {**os.environ, **inherited}
            environment[startbild.ENV_BOOTSTRAP_MS] = str(round((perf_counter() - started) * 1000))
            options["env"] = environment
        return run_process([str(python), str(ROOT / "main.py"), *application_args], cwd=ROOT, gui=konsole,
                           **options).returncode
    except SetupError as exc:
        print("Fehler:", str(exc))
        return 1
    except (OSError, subprocess.SubprocessError):
        print("Installation oder Start fehlgeschlagen. Schreibrechte und Python-Installation prüfen.")
        return 1
    finally:
        if channel is not None:
            channel.fertig()


if __name__ == "__main__":
    raise SystemExit(main())
