"""Installer scope is app metadata; working data always belongs to the current user."""
from PySide6.QtCore import QObject
from document_search import console_process

import json
import os
from pathlib import Path,PureWindowsPath
import subprocess  # noqa: F401 (used by other modules)
import sys


def application_scope():
    if not getattr(sys,'frozen',False):return 'user'
    path=Path(sys.executable).parent/'installation.json'
    try:
        if path.stat().st_size>1024:return 'user'
        value=json.loads(path.read_text(encoding='utf-8-sig'))
        if value.get('schema')==1 and value.get('scope') in {'user','machine'}:return value['scope']
    except (OSError,ValueError,TypeError,AttributeError):pass
    # Installer releases before 0.36.0 were exclusively per-user.
    return 'user'


def tool_scope(path='',rows=()):
    if not path:return application_scope()
    active=PureWindowsPath(path)
    matches=set()
    for row in rows:
        location=row.get('InstallLocation','');scope=row.get('Scope')
        if location and scope in {'user','machine'} and active.is_relative_to(PureWindowsPath(location)):
            matches.add(scope)
    if len(matches)==1:return matches.pop()
    if matches:return ''
    for key,scope in (('ProgramFiles','machine'),('ProgramFiles(x86)','machine'),('LOCALAPPDATA','user')):
        root=os.environ.get(key)
        if root and active.is_relative_to(PureWindowsPath(root)):return scope
    return ''


class InstallationScopeTexts(QObject):
    pass


def scope_arguments(scope):
    return ('--scope',scope) if scope in {'user','machine'} else ()


def scope_text(scope):
    return {'user':InstallationScopeTexts.tr("For this user only"),'machine':InstallationScopeTexts.tr("For all users, administrator rights may be required")}.get(scope,InstallationScopeTexts.tr("Not clearly assigned; no additional installation"))


def app_description():
    if not getattr(sys,'frozen',False):return InstallationScopeTexts.tr("Git / source code, per user")
    return 'Installer · '+scope_text(application_scope())


def update_notice():
    return (InstallationScopeTexts.tr("This installation applies to all users. The update needs administrator rights and may trigger a Windows UAC prompt. ") if application_scope()=='machine' else '')


def launch_update(path):
    path=Path(path)
    return console_process.popen([str(path),'/ALLUSERS' if application_scope()=='machine' else '/CURRENTUSER'],cwd=path.parent, purpose='application_installer', gui=True)
