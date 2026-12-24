"""Installed Windows browsers and account-specific launch arguments."""

from dataclasses import dataclass
import os
from pathlib import Path, PureWindowsPath
import re
from threading import Lock

from ..errors import ConfigurationError, UserCancelled
from PySide6.QtCore import QObject


class BrowserProfilesTexts(QObject):
    pass


BROWSER_NAMES = {'chrome': 'Google Chrome', 'edge': 'Microsoft Edge', 'firefox': 'Mozilla Firefox'}
EXECUTABLES = {'chrome.exe': 'chrome', 'msedge.exe': 'edge', 'firefox.exe': 'firefox'}
CLIENTS = r'SOFTWARE\Clients\StartMenuInternet'
APP_PATHS = r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths'
PROFILE_CREATION = Lock()
HTTPS_CHOICE = r'Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice'


def command_executable(command):
    match = re.match(r'^\s*(?:"([^"]+)"|(.+?\.exe)(?=\s|$))', command, flags=re.I)
    return os.path.expandvars(next(filter(None, match.groups()))) if match else ''


def installed_browsers(registry=None, *, local_data=None, exists=None):
    if registry is None:
        if os.name != 'nt':
            return {}
        import winreg as registry
    exists = exists or (lambda path: Path(path).is_file())
    found = {}
    for hive in (registry.HKEY_CURRENT_USER, registry.HKEY_LOCAL_MACHINE):
        try:
            with registry.OpenKey(hive, CLIENTS) as root:
                names = [registry.EnumKey(root, index) for index in range(registry.QueryInfoKey(root)[0])]
        except OSError:
            names = ()
        for name in names:
            try:
                with registry.OpenKey(hive, CLIENTS + '\\' + name + r'\shell\open\command') as key:
                    path = command_executable(registry.QueryValueEx(key, '')[0])
            except OSError:
                continue
            executable = PureWindowsPath(path)
            if (executable.is_absolute() and 'windowsapps' not in map(str.casefold, executable.parts)
                    and (kind := EXECUTABLES.get(executable.name.casefold())) and exists(path)):
                found.setdefault(kind, path)
    local_data = local_data if local_data is not None else os.environ.get('LOCALAPPDATA')
    if local_data:
        firefox_alias = str(Path(local_data) / 'Microsoft' / 'WindowsApps' / 'firefox.exe')
        if exists(firefox_alias):
            found.setdefault('firefox', firefox_alias)
    for hive in (registry.HKEY_CURRENT_USER, registry.HKEY_LOCAL_MACHINE):
        try:
            with registry.OpenKey(hive, APP_PATHS + r'\firefox.exe') as key:
                path = command_executable(registry.QueryValueEx(key, '')[0])
        except OSError:
            continue
        executable = PureWindowsPath(path)
        if (executable.is_absolute() and executable.name.casefold() == 'firefox.exe'
                and 'windowsapps' not in map(str.casefold, executable.parts) and exists(path)):
            found.setdefault('firefox', path)
    return found


def default_browser(registry=None):
    if registry is None:
        if os.name != 'nt':
            return None
        import winreg as registry
    try:
        with registry.OpenKey(registry.HKEY_CURRENT_USER, HTTPS_CHOICE) as key:
            identifier = registry.QueryValueEx(key, 'ProgId')[0].casefold()
    except OSError:
        return None
    return next((kind for prefix, kind in (('chromehtml', 'chrome'), ('msedgehtm', 'edge'),
                                          ('firefoxurl', 'firefox')) if identifier.startswith(prefix)), None)


@dataclass(frozen=True)
class BrowserPlan:
    arguments: tuple[str, ...] = ()
    create: tuple[str, ...] = ()
    profile_dir: Path | None = None
    notice: str = ''


def plan_browser(config, url, profile_root, *, available=None, windows_default=None):
    available = installed_browsers() if available is None else available
    choice = config.dsm_browser
    standard = not config.account_id or config.account_id == (
        config.browser_default_account_id or config.main_account_id or config.account_id
    )
    if choice == 'windows' and standard:
        return BrowserPlan()
    kind = (windows_default or default_browser()) if choice == 'windows' else choice
    executable = available.get(kind)
    if not executable:
        notice = (BrowserProfilesTexts.tr("The chosen browser is missing. The Windows default is used.") if choice != 'windows'
                  else BrowserProfilesTexts.tr("The Windows default browser has no separate profile for the result's account."))
        return BrowserPlan(notice=notice)
    profile = 'Default' if standard else 'SDS-' + config.account_id[:20]
    notice = (BrowserProfilesTexts.tr("If the account profile does not exist yet, sign in to DSM there once it is created.")
              if choice == 'windows' and not standard else '')
    if standard and kind == 'firefox':
        return BrowserPlan((executable, url))
    if kind != 'firefox':
        if standard:
            return BrowserPlan((executable, '--profile-directory=Default', url))
        directory = Path(profile_root) / config.account_id / kind
        return BrowserPlan((executable, '--user-data-dir=' + str(directory),
                            '--profile-directory=' + profile, url), profile_dir=directory, notice=notice)
    directory = Path(profile_root) / config.account_id / kind
    return BrowserPlan((executable, '-P', profile, '-no-remote', url),
                       (executable, '-CreateProfile', f'{profile} {directory}'), directory, notice)


def launch_browser(plan, cancelled):
    from .. import console_process

    if cancelled.is_set():
        raise UserCancelled()
    if plan.profile_dir is not None:
        from ..data_migration import local_path

        directory = local_path(plan.profile_dir)
        with PROFILE_CREATION:
            marker = directory / '.sds-profile'
            if not marker.is_file():
                if directory.exists():
                    raise ConfigurationError(lambda: BrowserProfilesTexts.tr("The destination folder of the browser profile is already in use."))
                directory.parent.mkdir(parents=True, exist_ok=True)
                if plan.create:
                    import subprocess

                    result = console_process.run(plan.create, purpose='browser_profile', timeout=30,
                                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if result.returncode or not directory.is_dir():
                        raise ConfigurationError(lambda: BrowserProfilesTexts.tr("Firefox could not create the profile for this account."))
                else:
                    directory.mkdir()
                marker.touch()
    if cancelled.is_set():
        raise UserCancelled()
    console_process.popen(plan.arguments, purpose='dsm_browser', gui=True)


def delete_profiles(root, account):
    from shutil import rmtree
    from ..data_migration import local_path

    if not re.fullmatch('[0-9a-f]{64}', account):
        raise ConfigurationError(lambda: BrowserProfilesTexts.tr("Invalid mapping for the browser profile."))
    for kind in BROWSER_NAMES:
        directory = local_path(Path(root) / account / kind)
        if (directory / '.sds-profile').is_file():
            rmtree(directory)
