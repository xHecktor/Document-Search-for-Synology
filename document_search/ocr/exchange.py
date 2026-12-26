"""Private export registry and verified return of externally recognized PDFs.

The exported manifest is a human-readable mapping, never authority to overwrite
an arbitrary path. The authoritative mapping remains in the app's local database.
"""
from dataclasses import dataclass,replace
from datetime import datetime
import json
import os
from pathlib import Path,PurePosixPath
import re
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
PATTERNS='{name}_OCR;{name}-OCR;{name} OCR;{name} (2)'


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
    """Copy to a new file; a copy that is not finished does not stay, because a Hot Folder would pick it up."""
    destination=Path(destination)
    with Path(source).open('rb') as incoming:
        outgoing=destination.open('xb')
        try:
            with outgoing:
                if os.name!='nt':destination.chmod(0o600)
                copy_bounded(incoming,outgoing,MAXIMUM,event)
        except BaseException:
            destination.unlink(missing_ok=True)
            raise


def abbyy_errors(directory, created):
    from .abbyy_log import decode_log, log_errors, logs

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


def common_folder(paths):
    """Folder that contains all files, or None, for example on different drives."""
    try:return Path(os.path.commonpath([str(path.parent) for path in paths]))
    except ValueError:return None


def relative_target(path,roots,common):
    """Place below the export folder: below the nearest chosen folder, or as below the common folder."""
    matching=[Path(value) for value in roots if path.is_relative_to(Path(value))]
    if matching:
        parent=max(matching,key=lambda value:len(value.parts))
        return Path(parent.name)/path.relative_to(parent)
    return path.relative_to(common) if common is not None else Path(path.name)


def free_name(root,relative,used,token):
    """The name, with a mark if this export or the folder already has it."""
    def taken(value):
        folder=root/value.parent
        return value.as_posix().casefold() in used or folder.exists() and any(entry.name.casefold()==value.name.casefold() for entry in folder.iterdir())
    candidate=relative_name(relative.as_posix());number=0
    while taken(candidate):
        number+=1
        mark=token+('-'+str(number) if number>1 else '')
        candidate=relative.with_name(relative.stem+' (SDS '+mark+')'+relative.suffix)
    return candidate


def result_names(relative,patterns):
    """File names that a result may have; the name itself first, then the patterns in their order."""
    return [relative.name,*(pattern.replace('{name}',relative.stem)+'.pdf' for pattern in patterns.split(';')
                            if '{name}' in pattern and not any(c in pattern for c in '/\\:'))]


def returned_files(results,folder,*,recursive):
    """Files by lower-case name; the folder of the export has priority over all others."""
    parent=results/folder
    available={path.name.casefold():path for path in list(parent.iterdir())[:10000]} if parent.is_dir() else {}
    if not recursive or not results.is_dir():return available
    scanned=0
    for directory,folders,files in os.walk(results,followlinks=False):
        folders[:]=[name for name in folders if not (Path(directory)/name).is_symlink() and name not in {'#recycle','@eaDir'}]
        for filename in files:
            scanned+=1
            if scanned>10000:raise ConfigurationError(OcrExchangeTexts.tr("Too many returned files for reliable detection."))
            available.setdefault(filename.casefold(),Path(directory)/filename)
    return available


def complete_result(checked,original,pages):
    """Whether the result is an open PDF with all pages and text on every former image page."""
    required=set(original.no_text)&set(original.image_pages)
    return (checked.status in {'text','partial'} and checked.pages==pages
            and not (checked.encrypted or checked.signed or checked.restricted) and not required&set(checked.no_text))


def hot_folder_state(row,root,errors):
    """What the log of the Hot Folder and the exported file say about a missing or unusable result."""
    relative=relative_name(row.name)
    logged=next((line for line in errors if re.search(rf'(?<![\w.-]){re.escape(relative.name)}(?![\w.-])',line,re.IGNORECASE)),'')
    if row.status=='error' and not logged:return row
    state='error' if logged else 'waiting' if (root/relative).is_file() else 'processing'
    return replace(row,status=state,message=logged or row.message)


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
        root=safe_path(directory)
        identifier=uuid.uuid4().hex;created=datetime.now().astimezone().isoformat(timespec='seconds')
        complete=False;owned=[]
        try:
            entries=[];used=set();origins=origins or {}
            paths=[Path(item.path) for item in results]
            common=common_folder(paths)
            for path in paths:
                if event.is_set():raise UserCancelled()
                info=source_info(path,allow_smb=allow_smb)
                relative=Path(path.name) if structure=='flat' else relative_target(path,roots,common)
                name=free_name(root,relative,used,identifier[:8])
                used.add(name.as_posix().casefold())
                target=root/name;origin=origins.get(str(path))
                if check_write is not None:check_write(str(path),target.parent,event,origin)
                checked,exported_hash=self._copy(path,info,target,event,analyzer,owned)
                entries.append(dict(name=name.as_posix(),source=str(path),size=info.st_size,
                    mtime_ns=info.st_mtime_ns,sha256=exported_hash,pages=checked.pages,text_status=checked.status,
                    original=replace_path(checked,str(path)).to_dict(),origin=origin))
            info=root.stat(follow_symlinks=False)
            payload=dict(schema=2,abbyy=abbyy,created=created,account_id=account_id,entries=entries,roots=list(map(str,roots)),recursive=bool(recursive),directory_identity=[info.st_dev,info.st_ino],result_directory=str(result_directory or root),patterns=patterns or PATTERNS)
            with self.db:self.db.execute('INSERT INTO exports VALUES (?,?,?,?,0)',(identifier,created,str(root),json.dumps(payload,ensure_ascii=False)))
            complete=True;return dict(id=identifier,created=created,root=str(root),count=len(entries))
        finally:
            if not complete:
                for path in owned:path.unlink(missing_ok=True)

    @staticmethod
    def _copy(path,info,target,event,analyzer,owned):
        """Copy and check one PDF; returns its check and its digest."""
        target.parent.mkdir(parents=True,exist_ok=True)
        safe_path(target.parent)
        copy_pdf(path,target,event);owned.append(target)
        exported_hash=digest(target)
        if signature(path.stat(follow_symlinks=False))!=signature(info) or digest(path)!=exported_hash:
            raise ConfigurationError(OcrExchangeTexts.tr("A source file was changed during the export. Export canceled."))
        checked=analyzer(target,event)
        if checked.status=='uncheckable' or not checked.pages:
            raise ConfigurationError(OcrExchangeTexts.tr("A PDF file cannot be checked completely. Export canceled."))
        return checked,exported_hash

    def inspect(self,identifier,event,*,result_directory=None,analyzer=isolated_analysis,abbyy=False):
        root,payload=self.job(identifier);results=safe_path(result_directory or payload.get('result_directory') or root)
        abbyy=abbyy or payload.get('abbyy',False)
        errors=abbyy_errors(results,payload['created']) if abbyy else None
        rows=[]
        for entry in payload['entries']:
            if event.is_set():raise UserCancelled()
            row=self._inspect_entry(identifier,entry,payload,root,results,event,analyzer,errors)
            rows.append(replace(row,job=identifier,exported_at=payload['created'],abbyy=abbyy))
        with self.db:self.db.execute('INSERT OR REPLACE INTO inspections VALUES (?,?,?)',(identifier,datetime.now().astimezone().isoformat(timespec='seconds'),sum(row.status=='ready' for row in rows)))
        return tuple(rows)

    def _inspect_entry(self,identifier,entry,payload,root,results,event,analyzer,errors):
        """State of one exported file; ``errors`` are the entries of the Hot Folder log, None without a Hot Folder."""
        name=entry['name'];source=Path(entry['source']);target=results/relative_name(name)
        try:
            original=PdfResult.from_dict(entry['original'])
            info=source_info(source,allow_smb=True)
            imported=self.db.execute('SELECT source_sha,destination FROM imported WHERE job=? AND name=?',(identifier,name)).fetchone()
            if imported is not None and digest(source)==imported[0]:
                return ReturnRow(name,'imported',imported[1],str(source),imported[1],original=original)
            if info.st_size!=entry['size'] or info.st_mtime_ns!=entry['mtime_ns'] or digest(source)!=entry['sha256']:
                return ReturnRow(name,'conflict',OcrExchangeTexts.tr("Original changed since the export."),str(source),str(target),original=original)
            relative=relative_name(name)
            available=returned_files(results,relative.parent,recursive=payload.get('recursive'))
            problem=''
            for candidate in result_names(relative,payload.get('patterns',PATTERNS)):
                match=available.get(candidate.casefold())
                if match is None:continue
                target=safe_path(match,allow_smb=True);before=source_info(target,allow_smb=True)
                returned_hash=digest(target)
                if returned_hash==entry['sha256']:continue
                checked=analyzer(target,event)
                if signature(target.stat())!=signature(before) or digest(target)!=returned_hash:
                    problem=OcrExchangeTexts.tr("The result is still being written.")
                elif not complete_result(checked,original,entry['pages']):
                    problem=OcrExchangeTexts.tr("No complete readable text layer, or a different page count.")
                else:
                    return ReturnRow(name,'ready',OcrExchangeTexts.tr("Done, checked. Original unchanged."),str(source),str(target),returned_hash,original)
            row=ReturnRow(name,'error' if problem else 'unchanged',problem or OcrExchangeTexts.tr("Waiting for a changed PDF with a text layer."),
                          str(source),str(target),original=original)
            return row if errors is None else hot_folder_state(row,root,errors)
        except UserCancelled:raise
        except (OSError,ValueError,KeyError,ConfigurationError):
            return ReturnRow(name,'error',OcrExchangeTexts.tr("File not reliably readable or mapping invalid."),str(source),str(target))

    def inspect_all(self,event,*,abbyy_folders=()):
        rows=[]
        for job in self.jobs():
            try:rows.extend(self.inspect(job['id'], event, abbyy=Path(job['root']) in abbyy_folders))
            except (OSError,ValueError,ConfigurationError) as error:rows.append(ReturnRow(job['root'],'error',str(error),job=job['id'],exported_at=job['created']))
        return tuple(rows)
    def import_results(self,identifier,event,*,result_directory=None,replace_source=False,recycle_original=True,permissions=None,placement=None,analyzer=isolated_analysis,on_result=lambda result:None,check_write=None):
        root,payload=self.job(identifier);by_name={entry['name']:entry for entry in payload['entries']}
        outputs=[]
        for row in self.inspect(identifier,event,result_directory=result_directory,analyzer=analyzer):
            if event.is_set():raise UserCancelled()
            if row.status!='ready':continue
            entry=by_name[row.name];source=Path(row.source)
            origin=entry.get('origin') or {'account_id':payload.get('account_id','')}
            try:
                result=refusal(row,(permissions or {}).get(row.source,{}),replace_source=replace_source)
                if result is None:
                    authorize=None
                    if check_write is not None:
                        def authorize(folder,source=source,origin=origin):check_write(str(source),folder,event,origin)
                    result=import_file(row,entry,event,analyzer=analyzer,origin=origin,authorize=authorize,
                        replace_source=replace_source,recycle_original=recycle_original,placement=placement,roots=tuple(payload.get('roots',())))
                    with self.db:self.db.execute('INSERT OR REPLACE INTO imported VALUES (?,?,?,?)',(identifier,row.name,digest(source),result.output))
                    remove_exchanged(row,entry,root)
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

    def withdraw(self,identifier,name,event):
        """Cancel one handed off file: delete its unchanged copy and forget it. Results and originals stay."""
        try:root,payload=self.job(identifier)
        except (OSError,ValueError,KeyError,ConfigurationError):
            # The folder is gone or was replaced: only the record is closed, no file is touched.
            if event.is_set():raise UserCancelled() from None
            self._complete(identifier);return
        if event.is_set():raise UserCancelled()
        entry=next((entry for entry in payload['entries'] if entry['name']==name),None)
        if entry is None:return
        remaining=[item for item in payload['entries'] if item is not entry]
        try:
            if not remaining:self.finish(identifier,event);return
            target=safe_path(root/relative_name(name))
            if target.exists() and digest(target)==entry['sha256']:target.unlink()
        except PermissionError:
            raise ConfigurationError(OcrExchangeTexts.tr("The other program is using the file. Cancel again in a moment.")) from None
        payload['entries']=remaining
        with self.db:self.db.execute('UPDATE exports SET payload=? WHERE id=?',(json.dumps(payload,ensure_ascii=False),identifier))
        imported={row[0] for row in self.db.execute('SELECT name FROM imported WHERE job=?',(identifier,))}
        if all(item['name'] in imported for item in remaining):self._complete(identifier)

    def _complete(self,identifier):
        with self.db:self.db.execute('UPDATE exports SET completed=1 WHERE id=?',(identifier,))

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


def refusal(row,permission,*,replace_source):
    """Skipped result, or an error if the user has not approved a special document; None if it may be imported."""
    if permission.get('skip_reason'):
        return OcrResult(row.source,status=SKIPPED,message=skip_message(permission['skip_reason']),
                         mode='external',reason=permission['skip_reason'])
    if row.original.signed and not permission.get('allow_signed'):
        raise ConfigurationError(OcrExchangeTexts.tr("File-specific approval to remove the signature is missing."))
    if row.original.restricted and not permission.get('allow_restricted'):
        raise ConfigurationError(OcrExchangeTexts.tr("File-specific approval for the editing restriction is missing."))
    if row.original.encrypted and not permission.get('allow_unprotected_output'):
        raise ConfigurationError(OcrExchangeTexts.tr("File-specific approval for unencrypted output is missing."))
    if row.original.attachments and replace_source and not permission.get('allow_attachment_replace'):
        return OcrResult(row.source,status=SKIPPED,
                         message=OcrExchangeTexts.tr("Skipped: original with attachments not approved"),mode='external')
    return None


def check_copies(row,entry,info,snapshot,output,event,analyzer):
    """Both private copies must still be the files that were exported and checked."""
    if info.st_size!=entry['size'] or info.st_mtime_ns!=entry['mtime_ns'] or digest(snapshot)!=entry['sha256']:
        raise ConfigurationError(OcrExchangeTexts.tr("Original changed in the meantime. No import."))
    if digest(output)!=row.result_hash:raise ConfigurationError(OcrExchangeTexts.tr("OCR output changed since the check. Check again."))
    checked=analyzer(output,event)
    if checked.status=='uncheckable' or checked.pages!=entry['pages']:
        raise ConfigurationError(OcrExchangeTexts.tr("OCR output no longer completely readable."))
    if row.original.attachments:
        from ..pdf_audit.special import attachment_manifest
        if attachment_manifest(output)!=attachment_manifest(snapshot):
            raise ConfigurationError(OcrExchangeTexts.tr("Embedded attachments are missing or were changed. No result file saved."))


def import_file(row,entry,event,*,analyzer,origin,authorize,replace_source,recycle_original,placement,roots):
    """Save the checked result as a copy or in place of the original."""
    source=Path(row.source)
    with private_directory(prefix='sds-external-return-') as temporary:
        folder=Path(temporary);snapshot=folder/'original.pdf';output=folder/'result.pdf'
        info=source_info(source,allow_smb=True)
        copy_pdf(source,snapshot,event);copy_pdf(safe_path(row.result),output,event)
        check_copies(row,entry,info,snapshot,output,event,analyzer)
        if signature(source.stat(follow_symlinks=False))!=signature(info) or digest(source)!=entry['sha256']:
            raise ConfigurationError(OcrExchangeTexts.tr("Original changed during preparation. No import."))
        backup=journal=''
        if replace_source:
            backup,journal=replace_original(source,output,snapshot,signature(info),event,recycle=recycle_original,
                                            authorize_write=authorize,origin=origin)
            target=source
        elif placement is None:
            if authorize is not None:authorize(source.parent)
            target=publish(output,source.parent,source.stem,MAXIMUM,event,source_acl=source)
        else:
            from .placement import publish_result
            target=publish_result(output,source,placement,MAXIMUM,event,roots=roots,authorize_write=authorize)
    return OcrResult(str(source),str(target),'replaced' if replace_source else 'created',
        OcrExchangeTexts.tr("External OCR imported. Check image quality and NAS indexing."),entry['pages'],str(backup),str(journal),'external',
        account_id=origin.get('account_id',''))


def remove_exchanged(row,entry,root):
    """Delete only files owned by this export and still matching their recorded bytes.

    Shared folders themselves survive.
    """
    for path,checksum in ((row.result,row.result_hash),(root/relative_name(entry['name']),entry['sha256'])):
        path=safe_path(path)
        if path.exists() and digest(path)==checksum:path.unlink()


def replace_path(result,path):
    return replace(result,path=path)
