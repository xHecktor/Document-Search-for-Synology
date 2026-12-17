"""Explicit Git updates and Windows desktop integration, independent of DSM."""
from document_search import console_process


import os
from pathlib import Path
import shutil
import subprocess
import sys
import ast
import re
import time

from scripts.bootstrap import _git, setup_lock, SetupError
from .errors import SearchError
from PySide6.QtCore import QObject


class UpdatesTexts(QObject):
    pass


ROOT = Path(__file__).resolve().parents[1]
MESSAGES = {
    "available": "Ein Update ist verfügbar. Zur Installation wird das Programm neu gestartet.",
    "current": "Das Programm ist aktuell.",
    "unavailable": "Updates benötigen eine Git-Installation und einen Git-Checkout.",
    "branch": "Updates werden nur für den Branch main angeboten.",
    "modified": "Lokale Änderungen vorhanden. Update zum Schutz dieser Änderungen gesperrt.",
    "diverged": "Die lokale Version weicht ab. Ein automatisches Update ist nicht möglich.",
    "offline": "Update-Prüfung nicht möglich. Internetzugang und GitHub-Anmeldung prüfen.",
    "private": "Das GitHub-Repository ist privat oder für die Anwendung nicht zugänglich. Öffne GitHub im Browser, melde dich an und lade das Update dort herunter.",
    "no_release": "Für dieses Repository wurde noch kein reguläres Release veröffentlicht.",
    "incomplete": "Das Release kann nicht eindeutig geprüft werden. Kein installierbares Update bestätigt.",
    "timeout": "Die Updateprüfung hat ihr Zeitlimit erreicht. Später erneut versuchen.",
    "rate_limited": "GitHub begrenzt derzeit die Updateabfragen. Später erneut versuchen.",
    "upstream": "Der Branch main muss origin/main verfolgen. Git-Einstellungen prüfen.",
    "locked": "Ein anderer Start oder ein Update läuft. Bitte später erneut prüfen.",
}


def check_for_updates(root=ROOT):
    root = Path(root)
    if not (root / ".git").exists() or not shutil.which("git"):
        return "unavailable"
    try:
        with setup_lock(root):
            branch = _git(root, "branch", "--show-current")
            if branch.returncode or branch.stdout.strip() != "main":
                return "branch"
            upstream = _git(root, "rev-parse", "--abbrev-ref", "@{upstream}")
            if upstream.returncode or upstream.stdout.strip() != "origin/main":
                return "upstream"
            status = _git(root, "status", "--porcelain", "--untracked-files=no")
            if status.returncode or status.stdout.strip():
                return "modified"
            if _git(root, "fetch", "--quiet", "origin", "main").returncode:
                return "offline"
            current = _git(root, "rev-parse", "HEAD")
            latest = _git(root, "rev-parse", "FETCH_HEAD")
            if current.returncode or latest.returncode:
                return "offline"
            if current.stdout.strip() == latest.stdout.strip():
                return "current"
            ancestor = _git(root, "merge-base", "--is-ancestor", "HEAD", "FETCH_HEAD")
            return "available" if ancestor.returncode == 0 else "diverged"
    except (SetupError, PermissionError):
        return "locked"
    except (OSError, subprocess.SubprocessError):
        return "offline"


def check_update_details(root=ROOT):
    if getattr(sys,"frozen",False):
        from .installer_updates import check
        return check()
    state = check_for_updates(root)
    version = ""
    if state == "available":
        try:
            source = _git(root, "show", "FETCH_HEAD:document_search/__init__.py")
            if source.returncode == 0:
                for node in ast.parse(source.stdout).body:
                    if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "__version__" for target in node.targets):
                        value = ast.literal_eval(node.value)
                        if isinstance(value, str) and re.fullmatch(r"\d+\.\d+\.\d+", value):
                            version = value
        except (OSError, subprocess.SubprocessError, SyntaxError, ValueError):
            pass
    return state, version


def create_desktop_shortcut(root=ROOT, *, desktop=None):
    if os.name != "nt":
        raise SearchError(lambda: UpdatesTexts.tr("Desktop shortcuts are created on Windows."))
    root = Path(root).resolve()
    installed=getattr(sys,"frozen",False)
    if installed: root=Path(sys.executable).resolve().parent
    python = Path(sys.executable) if installed else root / ".venv/Scripts/pythonw.exe"
    if not python.exists():
        raise SearchError(lambda: UpdatesTexts.tr("First run start.cmd to set up the Python environment."))
    # Static PowerShell code: paths are data via environment, never interpolated code.
    script = """
$ErrorActionPreference = 'Stop'
$desktop = if ($env:SDS_SHORTCUT_DIR) { $env:SDS_SHORTCUT_DIR } else { [Environment]::GetFolderPath('DesktopDirectory') }
$target = Join-Path $desktop 'Document Search for Synology.lnk'
$previous = Join-Path $desktop 'Synology Document Search.lnk'
if ((Test-Path -LiteralPath $target) -or (Test-Path -LiteralPath $previous)) { throw 'Shortcut already exists' }
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($target)
$link.TargetPath = $env:SDS_SHORTCUT_TARGET
$link.Arguments = $env:SDS_SHORTCUT_ARGUMENTS
$link.WorkingDirectory = $env:SDS_INSTALL_ROOT
$link.Description = 'Document Search for Synology'
$link.Save()
"""
    environment = os.environ.copy()
    environment["SDS_INSTALL_ROOT"] = str(root)
    environment["SDS_SHORTCUT_TARGET"] = str(python)
    environment["SDS_SHORTCUT_ARGUMENTS"] = "" if installed else '"'+str(root / "scripts/launch.pyw")+'"'
    environment["SDS_SHORTCUT_DIR"] = str(desktop) if desktop else ""
    try:
        from .powershell import run_powershell
        code,_,_=run_powershell(script,env=environment,timeout=20)
    except (OSError, subprocess.SubprocessError):
        raise SearchError(lambda: UpdatesTexts.tr("The desktop shortcut could not be created.")) from None
    if code:
        raise SearchError(lambda: UpdatesTexts.tr("Desktop shortcut not created. Remove an existing shortcut with the same name or check desktop write permissions."))
    return True


def wait_for_exit(pid):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x00100000, False, pid)
        if handle:
            try:
                if kernel.WaitForSingleObject(handle, 120000) != 0:
                    raise RuntimeError("Das laufende Programm wurde nicht beendet.")
            finally:
                kernel.CloseHandle(handle)
        elif ctypes.get_last_error() != 87:
            raise RuntimeError("Das Ende des laufenden Programms konnte nicht geprüft werden.")
    else:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.2)
        raise RuntimeError("Das laufende Programm wurde nicht beendet.")


def restart_for_update(root=ROOT, *, settings_path=None, update=True, application_args=()):
    root = Path(root).resolve()
    python = Path(sys.executable)
    if getattr(sys, 'frozen', False) and not update:
        root = python.parent
        args = [str(python), "--wait-restart-pid", str(os.getpid())]
        options = {"env": dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"), "gui": True}
    else:
        if os.name == "nt" and python.with_name("pythonw.exe").exists():
            python = python.with_name("pythonw.exe")
        args = [str(python), str(root / "scripts/launch.pyw")]
        if update:
            args.append("--update")
        args.extend(["--wait-pid", str(os.getpid())])
        options = {}
    if settings_path is not None:
        path = settings_path if update else Path(settings_path).resolve()
        args.extend(["--settings", str(path)])
    args.extend(application_args)
    if os.name != "nt":
        options["start_new_session"] = True
    try:
        console_process.popen(args, cwd=root, **options, purpose='application_restart')
    except OSError:
        message = (lambda: UpdatesTexts.tr("The update restart could not be started.")) if update else (
            lambda: UpdatesTexts.tr("The restart could not be started."))
        raise SearchError(message) from None


def release_notes_placeholder(state):
    """Do not report a failed download if no new release notes were requested."""
    if state=="current":return "Keine neuen Änderungshinweise. Das Programm ist aktuell."
    if state=="available":return "Änderungshinweise konnten noch nicht geladen werden."
    return "Änderungshinweise stehen nach einer erfolgreichen Updateprüfung bereit."


def release_notes(version):
    """Bounded plain release text. The existing installer verifier is unchanged."""
    if getattr(sys, "frozen", False):
        from .installer_updates import latest
        found, release = latest()
        if found == version:
            text = release.get("body", "")
            return text[:30000] if isinstance(text, str) else ""
        return ""
    result = _git(ROOT, "show", "FETCH_HEAD:CHANGELOG.md")
    return result.stdout[:30000] if result.returncode == 0 else ""
