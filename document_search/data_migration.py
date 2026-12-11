"""Local 0.35.1 migration: keep backups and verify copies before renaming sources."""
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
from .data_paths import data_root


def local_path(path):
    path=Path(path).absolute()
    if str(path).startswith(('\\\\','//')):
        raise OSError('Übernahme benötigt einen lokalen Ordner.')
    for part in (path,*path.parents):
        if not part.exists() and not part.is_symlink():continue
        info=part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&(0x400|0x1000|0x40000|0x400000):
            raise OSError('Verknüpfungen und Platzhalter werden nicht übernommen.')
    return path


def digest(path):
    local_path(path)
    with Path(path).open('rb') as source:
        value=hashlib.sha256()
        for block in iter(lambda:source.read(1024*1024),b''):value.update(block)
        return value.hexdigest()


def snapshot(root):
    local_path(root)
    result={}
    for base,folders,files in os.walk(root,followlinks=False):
        for name in sorted(folders+files):
            path=local_path(Path(base)/name)
            if len(result)>=100000:raise OSError('Zu viele Dateien für die automatische Übernahme.')
            if path.is_dir():result[path.relative_to(root).as_posix()]=None
            elif path.is_file():result[path.relative_to(root).as_posix()]=(path.stat().st_size,digest(path))
            else:raise OSError('Unbekannter Dateityp im alten Arbeitsordner.')
    return result


def copy_verified(source,target):
    """Never overwrite a different target; on failure the old folder stays intact."""
    source,target=local_path(source),local_path(target)
    if not source.exists():return None
    if not source.is_dir():raise OSError('Der alte Arbeitsordner ist kein Ordner.')
    before=snapshot(source)
    existing=snapshot(target) if target.exists() else {}
    for name,value in before.items():
        if name in existing and existing[name]!=value:
            raise OSError('Arbeitsordner enthalten unterschiedliche gleichnamige Dateien. '
                          'Der alte Ordner bleibt unverändert; beide Ordner manuell prüfen.')
    target.mkdir(parents=True,exist_ok=True)
    for name,value in before.items():
        destination=local_path(target/name)
        if value is None:destination.mkdir(parents=True,exist_ok=True)
        elif name not in existing:
            destination.parent.mkdir(parents=True,exist_ok=True)
            with destination.open('xb') as output:
                try:
                    with (source/name).open('rb') as incoming:shutil.copyfileobj(incoming,output,1024*1024)
                    output.flush();os.fsync(output.fileno())
                except BaseException:
                    output.close();destination.unlink(missing_ok=True);raise
            shutil.copystat(source/name,destination,follow_symlinks=False)
    copied=snapshot(target)
    if any(copied.get(name)!=value for name,value in before.items()) or snapshot(source)!=before:
        raise OSError('Übernahme konnte nicht bestätigt werden. Der alte Ordner bleibt erhalten.')
    old=source.with_name(source.name+'_alt-'+date.today().isoformat())
    suffix=1
    while old.exists():
        old=source.with_name(source.name+'_alt-'+date.today().isoformat()+'-'+str(suffix));suffix+=1
    source.rename(old)
    return old


def backup_file(path,*,database=False):
    path=local_path(path)
    if not path.exists():return
    backup=local_path(path.with_name(path.name+'.v0351.bak'))
    try:descriptor=os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:return
    try:
        with os.fdopen(descriptor,'wb') as output:
            if not database:
                with path.open('rb') as incoming:shutil.copyfileobj(incoming,output)
                output.flush();os.fsync(output.fileno())
        if database:
            source=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
            target=sqlite3.connect(backup)
            try:source.backup(target)
            finally:target.close();source.close()
    except BaseException:
        backup.unlink(missing_ok=True);raise


def migrate(settings_path,*,home=None,root=None):
    """Called before the first settings read; a failed migration remains retryable."""
    settings_path=local_path(settings_path)
    directory=settings_path.parent
    marker=local_path(directory/'migration-0360.json')
    if marker.exists():return
    for name in ('settings.json','search-history.json','saved-searches.json'):
        backup_file(settings_path if name=='settings.json' else directory/name)
    backup_file(directory/'pdf-audit.sqlite',database=True)
    # Existing loaders validate and migrate their actual legacy formats.
    from .search.suggestions import SearchHistory
    from .config.saved_searches import SavedSearches
    from .pdf_audit.cache import AuditCache
    history=SearchHistory(directory/'search-history.json')
    if history.path.exists():
        schema,entries,_=history.document()
        if schema<3:history.write(entries)
    saved=SavedSearches(directory/'saved-searches.json')
    if saved.path.exists():saved.documents()
    if (directory/'pdf-audit.sqlite').exists():
        cache=AuditCache(directory/'pdf-audit.sqlite');cache.close()
    home=Path.home() if home is None else Path(home)
    root=data_root() if root is None else Path(root)
    for old,new in (('SDS-Labor','Labor'),('SDS-Abnahme','Abnahme'),('SDS-Abahme','Abnahme')):
        copy_verified(home/old,root/new)
    directory.mkdir(parents=True,exist_ok=True)
    with marker.open('x',encoding='utf-8') as output:
        json.dump({'version':'0.36.0'},output);output.write('\n')
