"""Sequential, cancellable PDF jobs; no unsolicited network reads or hydration."""
from dataclasses import replace
from document_search import console_process

import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from .analyzer import PdfResult
from ..ocr.private_temp import private_directory
from .cache import AuditCache, signature
from ..errors import UserCancelled, ConfigurationError

PLACEHOLDER=0x1000|0x40000|0x400000
REPARSE=0x400
MAX_FILES=200000


def network_path(path):
    text=str(path)
    if text.startswith('\\\\') or text.startswith('//'): return True
    if os.name=='nt':
        import ctypes
        drive=Path(path).anchor
        if drive and ctypes.windll.kernel32.GetDriveTypeW(drive)==4: return True
    return False


def candidates(roots,cancelled,*,allow_smb=False):
    files=[]; seen=set()
    for root in roots:
        if cancelled.is_set(): raise UserCancelled()
        if network_path(root) and not allow_smb: raise ConfigurationError('SMB-Prüfung ist nicht aktiviert.')
        root=Path(root)
        info=root.stat(follow_symlinks=False)
        if getattr(info,'st_file_attributes',0)&PLACEHOLDER: raise ConfigurationError('Der ausgewählte Ordner ist ein Online-Platzhalter.')
        resolved=root.resolve()
        if network_path(resolved) and not allow_smb: raise ConfigurationError('Der Ordner verweist auf einen Netzwerkpfad.')
        for directory,dirs,names in os.walk(resolved,followlinks=False):
            if cancelled.is_set(): raise UserCancelled()
            safe=[]
            for name in dirs:
                folder=Path(directory)/name
                try:
                    flags=getattr(folder.stat(follow_symlinks=False),'st_file_attributes',0)
                    if not folder.is_symlink() and not flags&(PLACEHOLDER|REPARSE): safe.append(name)
                except OSError: pass
            dirs[:]=safe
            for name in names:
                if name.lower().endswith('.pdf'):
                    path=Path(directory)/name
                    key=os.path.normcase(str(path))
                    if key not in seen: seen.add(key); files.append(path)
                    if len(files)>MAX_FILES: raise ConfigurationError('Mehr als 200.000 PDFs; kleinere Ordner auswählen.')
    return files


def isolated_analysis(path,cancelled,*,timeout=60,password=None,prepare_output=None,allow_restricted=False,allow_signed=False,flatten_pages=None):
    with private_directory(prefix='sds-pdf-check-') as directory:
        root=Path(directory); job=root/'job.json'; output=root/'result.json'
        job.write_text(json.dumps({'path':str(path), 'prepare_output':str(prepare_output) if prepare_output else None, 'allow_restricted':allow_restricted, 'allow_signed':allow_signed, 'flatten_pages':flatten_pages},ensure_ascii=False),encoding='utf-8')
        command=[sys.executable,'--pdf-worker',str(job),str(output)] if getattr(sys,'frozen',False) else [sys.executable,'-m','document_search.pdf_audit.worker',str(job),str(output)]
        options={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {'start_new_session':True}
        process=console_process.popen(command,cwd=Path(__file__).resolve().parents[2],stdin=subprocess.PIPE if password is not None else subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,**options, purpose='pdf_audit_worker')
        if password is not None:
            try:
                process.stdin.write(json.dumps({"password":password}).encode("utf-8"))
                process.stdin.close()
            except (BrokenPipeError, OSError):
                pass
        password = None
        deadline=time.monotonic()+timeout
        try:
            while process.poll() is None:
                if cancelled.wait(0.05): raise UserCancelled()
                if time.monotonic()>deadline: return PdfResult(str(path),'uncheckable',reason='Zeitlimit von 60 Sekunden überschritten.')
            if process.returncode or not output.is_file() or output.stat().st_size>2*1024*1024:
                return PdfResult(str(path),'uncheckable',reason='PDF-Prüfprozess konnte die Datei nicht vollständig prüfen.')
            result=PdfResult.from_dict(json.loads(output.read_text(encoding='utf-8')))
            if result.path!=str(path): raise ValueError('Unexpected PDF result path')
            return result
        finally:
            if process.poll() is None: process.kill()
            process.wait(timeout=10)


class PdfAudit:
    def __init__(self,cache_path,*,analyzer=isolated_analysis,cache_limit=25000): self.cache_path=cache_path; self.analyzer=analyzer;self.cache_limit=cache_limit

    def scan(self,roots,cancelled,progress,*,allow_smb=False):
        files=candidates(roots,cancelled,allow_smb=allow_smb)
        progress(0,len(files),None)
        cache=AuditCache(self.cache_path,limit=self.cache_limit)
        try:
            for index,path in enumerate(files,1):
                if cancelled.is_set(): raise UserCancelled()
                result=None; identity=None
                try:
                    info=path.stat(follow_symlinks=False)
                    if path.is_symlink() or getattr(info,'st_file_attributes',0)&REPARSE and not os.path.isfile(path):
                        result=PdfResult(str(path),'uncheckable',reason='Verknüpfung wird nicht automatisch verfolgt.')
                    elif getattr(info,'st_file_attributes',0)&PLACEHOLDER:
                        result=PdfResult(str(path),'uncheckable',reason='Online-Platzhalter; wird nicht heruntergeladen.')
                    elif path.resolve().parent != path.parent.resolve():
                        result=PdfResult(str(path),"uncheckable",reason="Datei verweist außerhalb des ausgewählten Ordners.")
                    elif network_path(path.resolve()) and not allow_smb:
                        result=PdfResult(str(path),'uncheckable',reason='Netzwerkzugriff nicht aktiviert.')
                    else:
                        identity=signature(info,path); result=cache.get(path,identity)
                        if result is None:
                            result=self.analyzer(path,cancelled)
                            after=path.stat(follow_symlinks=False)
                            if signature(after,path)!=identity: result=PdfResult(str(path),'uncheckable',reason='Datei wurde während der Prüfung verändert.')
                            elif result.status!='uncheckable':
                                result=replace(result,identity=identity)
                                cache.put(result,identity)
                except OSError: result=PdfResult(str(path),'uncheckable',reason='Datei nicht erreichbar.')
                progress(index,len(files),result)
        finally: cache.close()


def export_csv(path,results):
    from .special import hint_labels
    def cell(value):
        value=str(value)
        return "'"+value if value.startswith(('=','+','-','@','\t','\r')) else value
    with open(path,'w',encoding='utf-8-sig',newline='') as target:
        writer=csv.writer(target,delimiter=';')
        writer.writerow(['Dateipfad','Ergebnis','Seiten','Ohne Text','Wenig Text','Bildseiten','Vermutlich Scan ohne OCR','Hinweis','Hinweise'])
        for result in results:
            writer.writerow([cell(result.path),result.status,result.pages,','.join(map(str,result.no_text)),','.join(map(str,result.sparse)),
                             ','.join(map(str,result.image_pages)),'Ja' if result.suspected_scan else 'Nein',cell(result.reason),
                             cell(' · '.join(hint_labels(result, full=True)))])
