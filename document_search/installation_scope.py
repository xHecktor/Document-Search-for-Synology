"""Installer scope is app metadata; working data always belongs to the current user."""
from document_search import console_process

import json
import os
from pathlib import Path,PureWindowsPath
import subprocess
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


def scope_arguments(scope):
    return ('--scope',scope) if scope in {'user','machine'} else ()


def scope_text(scope):
    return {'user':'Nur für diesen Benutzer','machine':'Für alle Benutzer, Administratorrechte können erforderlich sein'}.get(scope,'Nicht eindeutig zugeordnet; keine zusätzliche Installation')


def app_description():
    if not getattr(sys,'frozen',False):return 'Git / Quellcode, je Benutzer'
    return 'Installer · '+scope_text(application_scope())


def update_notice():
    return ('Diese Installation gilt für alle Benutzer. Das Update benötigt Administratorrechte '
            'und kann eine Windows-UAC-Abfrage auslösen. ' if application_scope()=='machine' else '')


def launch_update(path):
    path=Path(path)
    return console_process.popen([str(path),'/ALLUSERS' if application_scope()=='machine' else '/CURRENTUSER'],cwd=path.parent, purpose='application_installer', gui=True)
