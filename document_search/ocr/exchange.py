"""Private export registry and verified return of externally recognized PDFs.

The exported manifest is a human-readable mapping, never authority to overwrite
an arbitrary path. The authoritative mapping remains in the app's local database.
"""
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path,PurePosixPath
import shutil
import sqlite3
import uuid

from PySide6.QtCore import QObject

from ..errors import ConfigurationError,UserCancelled
from ..pdf_audit.analyzer import PdfResult
from ..pdf_audit.cache import signature
from ..pdf_audit.engine import isolated_analysis,network_path,PLACEHOLDER
from .private_temp import private_directory,protect_directory
from .replacement import digest,replace_original,ReplacementUnconfirmed
from .engine import copy_bounded,publish,OcrResult,skip_message,SKIPPED



class OcrExchangeTexts(QObject):
    pass


MAXIMUM=128*1024*1024
MANIFEST='sds-export.json'


def safe_path(value,*,allow_smb=False):
    from .long_paths import native_path
    path=Path(value)
    if not path.is_absolute():raise ConfigurationError(OcrExchangeTexts.tr("An absolute exchange path is required."))
    if network_path(path) and not allow_smb:raise ConfigurationError(OcrExchangeTexts.tr("SMB access was not confirmed."))
    for item in (path,*path.parents):
        physical = Path(native_path(item))
        if physical.is_symlink() or physical.exists() and getattr(physical.lstat(),'st_file_attributes',0)&0x400:
            raise ConfigurationError(OcrExchangeTexts.tr("Links and redirections are not allowed for the exchange."))
    return path


def source_info(path,*,allow_smb=False):
    path=safe_path(path,allow_smb=allow_smb);info=path.stat(follow_symlinks=False)
    if getattr(info,'st_file_attributes',0)&PLACEHOLDER:
        raise ConfigurationError(OcrExchangeTexts.tr("Online placeholders are not exported or returned."))
    if not path.is_file() or path.suffix.casefold()!='.pdf' or not 0<info.st_size<=MAXIMUM:
        raise ConfigurationError(OcrExchangeTexts.tr("Only locally available PDF files up to 128 MiB are allowed."))
    return info


def copy_pdf(source,destination,event):
    with Path(source).open('rb') as incoming,Path(destination).open('xb') as outgoing:
        if os.name!='nt':Path(destination).chmod(0o600)
        copy_bounded(incoming,outgoing,MAXIMUM,event)


def abbyy_errors(directory, created):
    from .abbyy_batch import decode_log, log_errors, logs

    try:
        since = datetime.fromisoformat(created).timestamp()
        candidates = logs(directory)
    except (OSError, ValueError):
        return ()
    errors = []
    for path, (modified, size) in sorted(candidates.items(), key=lambda item: item[1][0], reverse=True)[:64]:
        if modified < int(since * 10**9) or not 0 < size <= 1024**2:
            continue
        try:
            safe_path(path, allow_smb=True)
            with path.open('rb') as stream:
                data = stream.read(1024**2 + 1)
            if len(data) <= 1024**2:
                errors.extend(log_errors(decode_log(data)))
        except (OSError, UnicodeError, ConfigurationError):
            continue
    return tuple(errors)


def relative_name(path):
    if not isinstance(path,str):raise ConfigurationError(OcrExchangeTexts.tr("Invalid export mapping."))
    value=PurePosixPath(path)
    if value.is_absolute() or any(part in {'..','.'} for part in value.parts) or '\\' in path or ':' in path or not value.parts:
        raise ConfigurationError(OcrExchangeTexts.tr("Invalid relative path in the exchange job."))
    return Path(*value.parts)


@dataclass(frozen=True)
class ReturnRow:
    name:str
    status:str
    message:str=''
    source:str=''
    result:str=''
    result_hash:str=''
    original:object=None
    job:str=""
    exported_at:str=""
    abbyy:bool=False


def open_jobs(path):
    """Open jobs without creating anything: no file means no jobs. Reads the drive, so call it on a worker."""
    path=Path(path)
    if not path.is_file():return ()
    db=sqlite3.connect(path,timeout=10)
    try:
        tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return read_jobs(db,inspected='inspections' in tables) if 'exports' in tables else ()
    finally:db.close()


def read_jobs(db,*,inspected=True):
    ready,join=('i.ready,i.checked',' LEFT JOIN inspections i ON i.job=e.id') if inspected else ('0,NULL','')
    rows=db.execute(f'SELECT e.id,e.created,e.root,{ready} FROM exports e{join} WHERE completed=0 ORDER BY e.created DESC LIMIT 1000')
    return tuple(dict(id=row[0],created=row[1],root=row[2],ready=row[3] or 0,checked=row[4] or '') for row in rows)


class ExchangeStore:
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        protect_directory(self.path.parent)
        self.db=sqlite3.connect(self.path,timeout=10)
        self.db.execute('PRAGMA max_page_count=16384')
        self.db.execute('CREATE TABLE IF NOT EXISTS exports (id TEXT PRIMARY KEY,created TEXT NOT NULL,root TEXT NOT NULL,payload TEXT NOT NULL,completed INTEGER NOT NULL DEFAULT 0)')
        self.db.execute('CREATE TABLE IF NOT EXISTS imported (job TEXT NOT NULL,name TEXT NOT NULL,source_sha TEXT NOT NULL,destination TEXT NOT NULL,PRIMARY KEY(job,name))')
        self.db.execute('CREATE TABLE IF NOT EXISTS inspections (job TEXT PRIMARY KEY,checked TEXT NOT NULL,ready INTEGER NOT NULL)')
    def close(self):self.db.close()
    def jobs(self):
        return read_jobs(self.db)
    def job(self,identifier):
        row=self.db.execute('SELECT root,payload FROM exports WHERE id=? AND completed=0',(identifier,)).fetchone()
        if row is None:raise ConfigurationError(OcrExchangeTexts.tr("This external job is no longer open."))
        payload=json.loads(row[1]);root=safe_path(row[0])
        info=root.stat(follow_symlinks=False)
        if [info.st_dev,info.st_ino]!=payload['directory_identity']:
            raise ConfigurationError(OcrExchangeTexts.tr("The exchange folder was replaced. No automatic import or deletion."))
        if payload.get('schema')==2:return root,payload
        manifest=safe_path(root/MANIFEST)
        if manifest.stat().st_size>32*1024*1024 or digest(manifest)!=payload['manifest_sha256']:
            raise ConfigurationError(OcrExchangeTexts.tr("The export record was changed. No automatic mapping."))
        return root,payload
    def export(self,results,directory,event,*,structure='preserve',roots=(),allow_smb=False,analyzer=isolated_analysis,result_directory=None,patterns=None,recursive=False,abbyy=False,origins=None,account_id="",check_write=None):
        if abbyy:structure='flat'
        if structure not in {'preserve','flat'} or not results or len(results)>25000:
            raise ConfigurationError(OcrExchangeTexts.tr("Choose PDFs and a valid folder structure."))
        base=safe_path(directory)
        identifier=uuid.uuid4().hex;created=datetime.now().astimezone().isoformat(timespec='seconds')
        root=base
        complete=False;owned=[]
        try:
            entries=[];used=set();origins=origins or {}
            paths=[Path(item.path) for item in results]
            try:common=Path(os.path.commonpath([str(path.parent) for path in paths]))
            except ValueError:common=None
            for item,path in zip(results,paths):
                if event.is_set():raise UserCancelled()
                info=source_info(path,allow_smb=allow_smb)
                relative=Path(path.name)
                if structure=='preserve':
                    matching=[Path(value) for value in roots if path.is_relative_to(Path(value))]
                    if matching:
                        parent=max(matching,key=lambda value:len(value.parts));relative=Path(parent.name)/path.relative_to(parent)
                    elif common is not None:relative=path.relative_to(common)
                candidate=relative_name(relative.as_posix());number=0
                def collision(value):
                    parent=root/value.parent
                    return value.as_posix().casefold() in used or parent.exists() and any(entry.name.casefold()==value.name.casefold() for entry in parent.iterdir())
                while collision(candidate):
                    number+=1;token=identifier[:8]+('-'+str(number) if number>1 else '')
                    candidate=relative.with_name(relative.stem+' (SDS '+token+')'+relative.suffix)
                used.add(candidate.as_posix().casefold())
                target = root / candidate
                if check_write is not None:
                    check_write(str(path), target.parent, event, origins.get(str(path)))
                target.parent.mkdir(parents=True, exist_ok=True)
                safe_path(target.parent)
                copy_pdf(path,target,event);owned.append(target)
                exported_hash=digest(target)
                if signature(path.stat(follow_symlinks=False))!=signature(info) or digest(path)!=exported_hash:
                    raise ConfigurationError(OcrExchangeTexts.tr("A source file was changed during the export. Export canceled."))
                checked=analyzer(target,event)
                if checked.status=='uncheckable' or not checked.pages:
                    raise ConfigurationError(OcrExchangeTexts.tr("A PDF file cannot be checked completely. Export canceled."))
                entries.append(dict(name=candidate.as_posix(),source=str(path),size=info.st_size,
                    mtime_ns=info.st_mtime_ns,sha256=exported_hash,pages=checked.pages,text_status=checked.status,
                    original=replace_path(checked,str(path)).to_dict(), origin=origins.get(str(path))))
            info=root.stat(follow_symlinks=False)
            payload=dict(schema=2,abbyy=abbyy,created=created,account_id=account_id,entries=entries,roots=list(map(str,roots)),recursive=bool(recursive),directory_identity=[info.st_dev,info.st_ino],result_directory=str(result_directory or root),patterns=patterns or '{name}_OCR;{name}-OCR;{name} OCR;{name} (2)')
            with self.db:self.db.execute('INSERT INTO exports VALUES (?,?,?,?,0)',(identifier,created,str(root),json.dumps(payload,ensure_ascii=False)))
            complete=True;return dict(id=identifier,created=created,root=str(root),count=len(entries))
        finally:
            if not complete:
                for path in owned:path.unlink(missing_ok=True)
    def inspect(self,identifier,event,*,result_directory=None,analyzer=isolated_analysis,abbyy=False):
        root,payload=self.job(identifier);results=safe_path(result_directory or payload.get('result_directory') or root)
        rows=[]
        abbyy = abbyy or payload.get('abbyy', False)
        errors = abbyy_errors(results, payload['created']) if abbyy else ()
        for entry in payload['entries']:
            if event.is_set():raise UserCancelled()
            name=entry['name'];source=Path(entry['source']);target=results/relative_name(name)
            try:
                original=PdfResult.from_dict(entry['original'])
                info=source_info(source,allow_smb=True)
                imported=self.db.execute('SELECT source_sha,destination FROM imported WHERE job=? AND name=?',(identifier,name)).fetchone()
                if imported is not None and digest(source)==imported[0]:
                    rows.append(ReturnRow(name,'imported',imported[1],str(source),imported[1],original=original));continue
                if info.st_size!=entry['size'] or info.st_mtime_ns!=entry['mtime_ns'] or digest(source)!=entry['sha256']:
                    rows.append(ReturnRow(name,'conflict',OcrExchangeTexts.tr("Original changed since the export."),str(source),str(target),original=original));continue
                relative=relative_name(name);parent=results/relative.parent
                names=[relative.name]
                for pattern in payload.get('patterns','{name}_OCR;{name}-OCR;{name} OCR;{name} (2)').split(';'):
                    if '{name}' not in pattern or any(c in pattern for c in '/\\:'):continue
                    names.append(pattern.replace('{name}',relative.stem)+'.pdf')
                available={path.name.casefold():path for path in list(parent.iterdir())[:10000]} if parent.is_dir() else {}
                if payload.get('recursive') and results.is_dir():
                    scanned=0
                    for directory,folders,files in os.walk(results,followlinks=False):
                        folders[:]=[name for name in folders if not (Path(directory)/name).is_symlink() and name not in {'#recycle','@eaDir'}]
                        for filename in files:
                            scanned+=1
                            if scanned>10000:raise ConfigurationError(OcrExchangeTexts.tr("Too many returned files for reliable detection."))
                            candidate=Path(directory)/filename;key=filename.casefold()
                            if key not in available:available[key]=candidate
                found=False;problem=''
                for candidate in names:
                    match=available.get(candidate.casefold())
                    if match is None:continue
                    target=safe_path(match,allow_smb=True);before=source_info(target,allow_smb=True)
                    returned_hash=digest(target)
                    if returned_hash==entry['sha256']:continue
                    found=True;checked=analyzer(target,event)
                    required=set(original.no_text)&set(original.image_pages)
                    if (signature(target.stat())!=signature(before) or digest(target)!=returned_hash):
                        problem=OcrExchangeTexts.tr("The result is still being written.");continue
                    if (checked.status not in {'text','partial'} or checked.pages!=entry['pages'] or checked.encrypted or checked.signed or checked.restricted or required&set(checked.no_text)):
                        problem=OcrExchangeTexts.tr("No complete readable text layer, or a different page count.");continue
                    problem='';break
                else:
                    status = 'error' if found else 'unchanged'
                    if abbyy:
                        import re
                        filename = re.escape(relative.name)
                        logged = next((line for line in errors if re.search(
                            rf'(?<![\w.-]){filename}(?![\w.-])', line, re.IGNORECASE)), '')
                        if logged:
                            status, problem = 'error', logged
                        elif not found:
                            status = 'waiting' if (root / relative).is_file() else 'processing'
                    rows.append(ReturnRow(name,status,problem or OcrExchangeTexts.tr("Waiting for a changed PDF with a text layer."),
                                          str(source),str(target),original=original))
                    continue
                rows.append(ReturnRow(name,'ready',OcrExchangeTexts.tr("Done, checked. Original unchanged."),str(source),str(target),returned_hash,original))
            except UserCancelled:raise
            except (OSError,ValueError,KeyError,ConfigurationError):
                rows.append(ReturnRow(name,'error',OcrExchangeTexts.tr("File not reliably readable or mapping invalid."),str(source),str(target)))
        with self.db:self.db.execute('INSERT OR REPLACE INTO inspections VALUES (?,?,?)',(identifier,datetime.now().astimezone().isoformat(timespec='seconds'),sum(row.status=='ready' for row in rows)))
        from dataclasses import replace
        return tuple(replace(row,job=identifier,exported_at=payload['created'],abbyy=abbyy) for row in rows)
    def inspect_all(self,event,*,abbyy_folders=()):
        rows=[]
        for job in self.jobs():
            try:rows.extend(self.inspect(job['id'], event, abbyy=Path(job['root']) in abbyy_folders))
            except (OSError,ValueError,ConfigurationError) as error:rows.append(ReturnRow(job['root'],'error',str(error),job=job['id'],exported_at=job['created']))
        return tuple(rows)
    def import_results(self,identifier,event,*,result_directory=None,replace_source=False,recycle_original=True,permissions=None,placement=None,analyzer=isolated_analysis,on_result=lambda result:None,check_write=None):
        root,payload=self.job(identifier);by_name={entry['name']:entry for entry in payload['entries']}
        rows=self.inspect(identifier,event,result_directory=result_directory,analyzer=analyzer);outputs=[]
        for row in rows:
            if event.is_set():raise UserCancelled()
            if row.status!='ready':continue
            entry=by_name[row.name];source=Path(row.source)
            try:
                permission=(permissions or {}).get(row.source,{})
                if permission.get('skip_reason'):
                    result = OcrResult(str(source), status=SKIPPED, message=skip_message(permission['skip_reason']),
                                       mode='external', reason=permission['skip_reason'])
                    outputs.append(result)
                    on_result(result)
                    continue
                if row.original.signed and not permission.get('allow_signed'):
                    raise ConfigurationError(OcrExchangeTexts.tr("File-specific approval to remove the signature is missing."))
                if row.original.restricted and not permission.get('allow_restricted'):
                    raise ConfigurationError(OcrExchangeTexts.tr("File-specific approval for the editing restriction is missing."))
                if row.original.encrypted and not permission.get('allow_unprotected_output'):
                    raise ConfigurationError(OcrExchangeTexts.tr("File-specific approval for unencrypted output is missing."))
                if row.original.attachments and replace_source and not permission.get('allow_attachment_replace'):
                    result = OcrResult(str(source), status=SKIPPED,
                                       message=OcrExchangeTexts.tr("Skipped: original with attachments not approved"), mode='external')
                    outputs.append(result)
                    on_result(result)
                    continue
                with private_directory(prefix='sds-external-return-') as temporary:
                    folder=Path(temporary);snapshot=folder/'original.pdf';output=folder/'result.pdf'
                    info=source_info(source,allow_smb=True)
                    copy_pdf(source,snapshot,event);copy_pdf(safe_path(row.result),output,event)
                    if info.st_size!=entry['size'] or info.st_mtime_ns!=entry['mtime_ns'] or digest(snapshot)!=entry['sha256']:
                        raise ConfigurationError(OcrExchangeTexts.tr("Original changed in the meantime. No import."))
                    if digest(output)!=row.result_hash:raise ConfigurationError(OcrExchangeTexts.tr("OCR output changed since the check. Check again."))
                    checked=analyzer(output,event)
                    if checked.status=='uncheckable' or checked.pages!=entry['pages']:
                        raise ConfigurationError(OcrExchangeTexts.tr("OCR output no longer completely readable."))
                    if row.original.attachments:
                        from ..pdf_audit.special import attachment_manifest
                        if attachment_manifest(output) != attachment_manifest(snapshot):
                            raise ConfigurationError(OcrExchangeTexts.tr("Embedded attachments are missing or were changed. No result file saved."))
                    if signature(source.stat(follow_symlinks=False))!=signature(info) or digest(source)!=entry['sha256']:
                        raise ConfigurationError(OcrExchangeTexts.tr("Original changed during preparation. No import."))
                    backup = journal = ''
                    origin = entry.get('origin') or {'account_id': payload.get('account_id', '')}
                    authorize = None
                    if check_write is not None:
                        def authorize(folder):
                            check_write(str(source), folder, event, origin)

                    if replace_source:
                        backup, journal = replace_original(
                            source, output, snapshot, signature(info), event, recycle=recycle_original,
                            authorize_write=authorize, origin=origin,
                        )
                        target = source
                    elif placement is None:
                        if authorize is not None:
                            authorize(source.parent)
                        target = publish(output, source.parent, source.stem, MAXIMUM, event, source_acl=source)
                    else:
                        from .placement import publish_result
                        roots = tuple(payload.get('roots', ()))
                        target = publish_result(output, source, placement, MAXIMUM, event,
                                                roots=roots, authorize_write=authorize)
                    result=OcrResult(str(source),str(target),'replaced' if replace_source else 'created',
                        OcrExchangeTexts.tr("External OCR imported. Check image quality and NAS indexing."),entry['pages'],str(backup),str(journal),'external',
                        account_id=origin.get('account_id', ''))
                    with self.db:self.db.execute('INSERT OR REPLACE INTO imported VALUES (?,?,?,?)',(identifier,row.name,digest(source),str(target)))
                    # Delete only files owned by this export and still matching
                    # their recorded bytes. Shared folders themselves survive.
                    returned=safe_path(row.result)
                    if returned.exists() and digest(returned)==row.result_hash:returned.unlink()
                    exported=safe_path(root/relative_name(entry['name']))
                    if exported.exists() and digest(exported)==entry['sha256']:exported.unlink()

            except ReplacementUnconfirmed as error:
                result=OcrResult(str(source),message=str(error),backup=str(error.backup),journal=str(error.journal),mode='external')
            except UserCancelled:raise
            except (OSError,ValueError,ConfigurationError) as error:
                result=OcrResult(str(source),message=str(error) if isinstance(error,ConfigurationError) else OcrExchangeTexts.tr("Import not possible. Check the original and backups."),mode='external')
            outputs.append(result);on_result(result)
        imported_count=self.db.execute('SELECT count(*) FROM imported WHERE job=?',(identifier,)).fetchone()[0]
        if imported_count==len(payload['entries']):
            with self.db:self.db.execute('UPDATE exports SET completed=1 WHERE id=?',(identifier,))
        return tuple(outputs)
    def finish(self,identifier,event):
        root,payload=self.job(identifier)
        if event.is_set():raise UserCancelled()
        if payload.get('schema')==2:
            for entry in payload['entries']:
                target=safe_path(root/relative_name(entry['name']))
                if target.exists() and digest(target)==entry['sha256']:target.unlink()
            with self.db:self.db.execute('UPDATE exports SET completed=1 WHERE id=?',(identifier,))
            return
        # Check the entire owned tree before removing anything; never traverse a junction.
        for parent,dirs,files in os.walk(root,followlinks=False):
            for name in dirs+files:safe_path(Path(parent)/name)
        shutil.rmtree(root)
        with self.db:self.db.execute('UPDATE exports SET completed=1 WHERE id=?',(identifier,))


def replace_path(result,path):
    from dataclasses import replace
    return replace(result,path=path)
