"""Independent PDF quality workspace with background jobs and a metadata-only cache."""

from dataclasses import replace

from pathlib import Path
import threading
from PySide6.QtCore import QThread, Signal
from ..pdf_audit.engine import PdfAudit, export_csv
from ..pdf_audit.cache import AuditCache, signature
from ..errors import UserCancelled, ConfigurationError
from .. import diagnostics

class AuditThread(QThread):
    progress = Signal(int, int, object)
    ended = Signal(str)
    snapshot_loaded = Signal(object)
    comparison_updated = Signal(int, object)
    stage = Signal(str)

    def __init__(
        self, cache, roots, allow_smb, parent=None, *, clear=False, export=None, load=False, cache_limit=25000,
        config=None, thorough=False,
    ):
        super().__init__(parent)
        self.cache, self.roots, self.allow_smb, self.clear = (
            cache,
            roots,
            allow_smb,
            clear,
        )
        self.export = export
        self.load = load
        self.save_note = ""
        self.cache_limit=cache_limit
        self.cancelled = threading.Event()
        self.config = config
        self.thorough = thorough

    def compare(self, results):
        if self.config is None:
            return
        from ..pdf_audit.comparison import compare_results

        def progress(count, total):
            self.progress.emit(count, total, None)
            self.stage.emit(f'Textebene mit Seitenbild abgleichen · {count} von {total} PDFs')

        cache = AuditCache(self.cache, limit=self.cache_limit)
        try:
            def changed(index, result):
                if result.identity:
                    cache.put(result, result.identity)
                self.comparison_updated.emit(index, result)

            compare_results(results, self.config, self.cancelled, changed, progress,
                            thorough=self.thorough, allow_smb=self.allow_smb)
        finally:
            cache.close()

    def run(self):
        try:
            if self.load:
                cache = AuditCache(self.cache)
                try:
                    snapshot = cache.load_scan()
                finally:
                    cache.close()
                self.snapshot_loaded.emit(snapshot)
                if snapshot is None:
                    self.ended.emit("Keine gespeicherte Prüfung vorhanden. Ordner auswählen und PDFs prüfen.")
                else:
                    from datetime import datetime
                    from ..pdf_audit.analyzer import ALGORITHM
                    date = datetime.fromtimestamp(snapshot['saved_at']).strftime('%d.%m.%Y %H:%M')
                    outdated = (' Ältere Prüfmethode. „PDFs prüfen“ aktualisiert die Ergebnisse.'
                                if snapshot['algorithm'] != ALGORITHM else '')
                    state = "abgeschlossen" if snapshot['complete'] else "unvollständig / pausiert"
                    self.ended.emit(f"Gespeicherter Stand vom {date} ({state}): "
                                    f"{len(snapshot['results'])} von {snapshot['total']} Ergebnissen geladen. "
                                    "Dateien wurden nicht erneut gelesen. Für aktuelle Ergebnisse Prüfung aktualisieren."
                                    + outdated)
                return
            elif self.export:
                export_csv(*self.export)
            elif self.clear:
                cache = AuditCache(self.cache)
                try:
                    cache.clear()
                finally:
                    cache.close()
            else:
                results, scanned, started, complete = [], 0, False, False
                def receive(count, total, result):
                    nonlocal scanned, started
                    started, scanned = True, count
                    if result:
                        results.append(result)
                    self.progress.emit(count, total, result)
                try:
                    PdfAudit(self.cache,cache_limit=self.cache_limit).scan(self.roots, self.cancelled, receive, allow_smb=self.allow_smb)
                    self.compare(results)
                    complete = True
                finally:
                    if started:
                        cache = AuditCache(self.cache)
                        try:
                            stored = cache.save_scan(results, self.roots, complete=complete, total=scanned)
                            self.save_note = f" {stored} von {scanned} Ergebnissen als letzten Stand gespeichert."
                        except Exception as error:
                            diagnostics.failure("pdf_audit_save", error)
                            self.save_note = " Letzter Stand konnte nicht gespeichert werden; CSV-Export ist möglich."
                        finally:
                            cache.close()
            self.ended.emit(
                "Prüfergebnisse exportiert."
                if self.export
                else (
                    f"{len(results)} PDFs · {sum(r.cached for r in results)} unverändert übernommen · {sum(not r.cached for r in results)} neu geprüft"
                    if not self.clear
                    else "PDF-Prüfcache gelöscht."
                )
            )
        except UserCancelled:
            self.ended.emit(
                "Pausiert. Erneutes Prüfen verwendet unveränderte Einzelprüfungen erneut." + self.save_note
            )
        except ConfigurationError as error:
            self.ended.emit(str(error))
        except Exception as error:
            diagnostics.failure("pdf_audit", error)
            self.ended.emit(
                "PDF-Prüfung konnte nicht abgeschlossen werden. Ordner und Diagnoseprotokoll prüfen."
            )


class FileAuditThread(AuditThread):
    """Explicit files only, never discover siblings or walk a folder."""
    loaded = Signal()

    def __init__(self,cache,paths,smb,parent=None,*,cache_limit=25000,config=None):
        super().__init__(cache,(),bool(smb),parent,cache_limit=cache_limit,config=config)
        self.paths=tuple(paths);self.smb_paths=frozenset(smb)
    def run(self):
        from ..pdf_audit.engine import isolated_analysis,PLACEHOLDER,network_path
        from ..pdf_audit.analyzer import PdfResult
        cache = None
        try:
            cache = AuditCache(self.cache, limit=self.cache_limit)
            results = []
            for count,path in enumerate(self.paths,1):
                if self.cancelled.is_set():raise UserCancelled()
                try:
                    source=Path(path);info=source.stat(follow_symlinks=False)
                    if source.is_symlink() or getattr(info,'st_file_attributes',0)&PLACEHOLDER:
                        result=PdfResult(path,'uncheckable',reason='Nicht vollständig lokal verfügbar. Keine Bereitstellung.')
                    elif network_path(source) and path not in self.smb_paths:
                        result=PdfResult(path,'uncheckable',reason='SMB-Zugriff nicht bestätigt.')
                    else:
                        identity = signature(info, source)
                        result = cache.get(source, identity)
                        if result is None:
                            result = isolated_analysis(source, self.cancelled)
                            if signature(source.stat(follow_symlinks=False), source) != identity:
                                result = PdfResult(path, 'uncheckable', reason='Datei wurde während der Prüfung verändert.')
                            elif result.status != 'uncheckable':
                                result = replace(result, identity=identity)
                                cache.put(result, identity)
                except OSError:result=PdfResult(path,'uncheckable',reason='Datei nicht erreichbar.')
                results.append(result)
                self.progress.emit(count,len(self.paths),result)
            self.loaded.emit()
            self.compare(results)
            self.ended.emit(f'{len(self.paths)} ausgewählte PDFs geprüft. OCR ist noch nicht gestartet.')
        except UserCancelled:self.ended.emit('Prüfung der Auswahl abgebrochen.')
        except Exception as error:
            diagnostics.failure('pdf_selection',error);self.ended.emit('Ausgewählte PDFs konnten nicht vollständig geprüft werden.')
        finally:
            if cache is not None:
                cache.close()


class OcrThread(QThread):
    progress = Signal(int, int, object)
    ended = Signal(str)
    stage = Signal(str)
    component_failed = Signal(str,str)

    password_required = Signal(str)

    def __init__(self, config, paths, allow_smb, parent=None, *, options=None, mode="missing", replace_source=False,skipped_before=0,abbyy_task_digest='',recycle_original=True, queue=None, roots=(), queue_lock=None, unreadable_action='auto', dictionary_path=None, check_write=None, account_id=""):
        super().__init__(parent)
        self.recycle_original=recycle_original
        self.skipped_before=skipped_before
        self.abbyy_task_digest=abbyy_task_digest
        self.config, self.paths, self.allow_smb = config, paths, allow_smb
        self.options = options or {}
        self.queue = queue
        self.queue_lock = queue_lock
        self.roots = tuple(roots)
        self.mode, self.replace_source = mode, replace_source
        self.cancelled = threading.Event()
        self.unreadable_action = unreadable_action
        self.dictionary_path = dictionary_path
        self.check_write = check_write
        self.account_id = account_id
        self._password_ready = threading.Event()
        self._password = None

    def request_password(self, path):
        self._password_ready.clear()
        self.password_required.emit(path)
        while not self._password_ready.wait(.1):
            if self.cancelled.is_set():
                raise UserCancelled()
        password, self._password = self._password, None
        return password

    def answer_password(self, password):
        self._password = password
        self._password_ready.set()

    def run(self):
        from ..ocr.discovery import probe
        from ..ocr.engine import OcrResult
        from ..ocr.engines import ENGINES
        from ..ocr.progress import file_progress
        running_engine=''
        try:
            total=len(self.paths);count=created=errors=0;skipped=self.skipped_before
            def collected(result, origin=None):
                nonlocal count,created,errors,skipped
                from dataclasses import replace

                origin = origin or self.options.get(result.source, {}).get('origin') or {}
                result = replace(result, account_id=origin.get('account_id') or self.account_id)
                if self.queue is not None and result.status != 'cancelled':
                    self.queue.finish(result.source, result)
                count+=1
                if result.status in {'created','replaced'}:created+=1
                elif result.status in {'skipped','cancelled'}:skipped+=1
                else:
                    errors+=1
                    if running_engine:self.component_failed.emit('ocrmypdf' if running_engine=='tesseract' else running_engine,result.message)
                self.progress.emit(count,total,result)
            paths=[]
            for path in self.paths:
                if self.cancelled.is_set():raise UserCancelled()
                if self.queue is not None:
                    output = self.queue.published_output(path)
                    if output:
                        collected(OcrResult(path, output, 'replaced' if self.replace_source else 'created',
                                            'Bereits veröffentlichtes OCR-Ergebnis wiedererkannt.'))
                        continue
                skip_reason = self.options.get(path, {}).get('skip_reason')
                if skip_reason:
                    from ..ocr.engine import skip_message
                    collected(OcrResult(path, status='skipped', message=skip_message(skip_reason), reason=skip_reason))
                    continue
                if self.mode=='auto':
                    from ..pdf_audit.engine import isolated_analysis,PLACEHOLDER,network_path
                    try:
                        source=Path(path);meta=source.stat(follow_symlinks=False)
                        safe=(not source.is_symlink() and not getattr(meta,'st_file_attributes',0)&PLACEHOLDER and
                              meta.st_size<=min(self.config.ocr_max_mb,128)*1024**2 and (self.allow_smb or not network_path(source)))
                        info=isolated_analysis(source,self.cancelled) if safe else None
                        options = self.options.get(path, {})
                        if (info is not None and info.status=='text'
                                and not (info.scant_scan or options.get('flatten_forms') or options.get('mismatch_pages'))):
                            collected(OcrResult(path,status='skipped',message='Übersprungen: bereits durchsuchbar (vollständig durchsuchbar)',pages=info.pages,mode='auto',reason='searchable'));continue
                    except OSError:pass
                paths.append(path)
            if self.paths and not paths:
                self.ended.emit(f'{created} verarbeitet, {skipped} übersprungen, {errors} Fehler');return
            tools=probe(self.config,self.cancelled)
            running_engine=tools.engine
            if not tools.ready:
                self.component_failed.emit(running_engine,tools.message)
                running_engine = ''
                for path in paths:
                    collected(OcrResult(path, message=tools.message))
                self.ended.emit(tools.message);return
            self.stage.emit(tools.message)
            if not self.paths:
                self.ended.emit(tools.message+' · Verfügbare OCR-Sprachen: '+', '.join(tools.languages));return
            self.progress.emit(count,total,None)
            for path in paths:
                if self.cancelled.is_set():raise UserCancelled()
                position = count + 1
                self.stage.emit(file_progress(position, total))
                def progress(text):
                    self.stage.emit(file_progress(position, total, text))

                options = self.options.pop(path, {})
                origin = options.pop('origin', None) or {'account_id': self.account_id}
                if self.check_write is not None:
                    def authorize(folder):
                        self.check_write(path, folder, self.cancelled, origin)

                    options.update(authorize_write=authorize, write_origin=origin)
                if options.pop('ask_password', False):
                    options['request_password'] = self.request_password
                options['unreadable_action'] = self.unreadable_action
                if self.unreadable_action == 'repair' and self.dictionary_path:
                    options['dictionary_path'] = self.dictionary_path
                if self.queue is not None:
                    options.update(roots=self.roots, before_publish=lambda target, digest: self.queue.expect_output(path, target, digest))
                def recognize(chain):
                    return ENGINES[chain.engine].process(
                        path, Path(path).parent, self.config, chain, self.cancelled,
                        progress=progress, allow_smb=self.allow_smb, mode=self.mode,
                        replace_source=self.replace_source, recycle_original=self.recycle_original, **options)

                result = recognize(tools)
                if tools.engine == 'paddleocr' and result.engine_failed and self.config.ocr_fallback:
                    from dataclasses import replace
                    from ..ocr.discovery import probe_tesseract

                    failure = 'PaddleOCR fehlgeschlagen: ' + result.message
                    self.component_failed.emit('paddleocr', result.message)
                    progress(failure + ' Tesseract wird geprüft …')
                    fallback = probe_tesseract(self.config, self.cancelled)
                    if fallback.ready:
                        diagnostics.event('ocr_engine_fallback', requested='paddleocr', selected='tesseract')
                        progress('Eingestellter Rückfall auf Tesseract.')
                        result = recognize(fallback)
                        result = replace(result, message=failure + ' Rückfall auf Tesseract. ' + result.message)
                    else:
                        result = replace(result, message=failure + ' ' + fallback.message)
                collected(result, origin)
            self.ended.emit(f'{created} verarbeitet, {skipped} übersprungen, {errors} Fehler'+(' · Abbruch angefordert' if self.cancelled.is_set() else ''))
        except UserCancelled:
            self.ended.emit('OCR abgebrochen. Abgeschlossene Dateien und Sicherungen bleiben erhalten.')
        except ConfigurationError as error:
            if running_engine:self.component_failed.emit('ocrmypdf' if running_engine=='tesseract' else running_engine,str(error))
            self.ended.emit(str(error))
        except Exception as error:
            diagnostics.failure('ocr',error);self.ended.emit('OCR fehlgeschlagen. Installation und Diagnoseprotokoll prüfen.')
        finally:
            self._password = None
            self.options.clear()
            if self.queue_lock is not None:
                self.queue_lock.unlock()



class RestoreThread(QThread):
    ended = Signal(str)

    def __init__(self, journal, parent=None, *, check_write=None):
        super().__init__(parent)
        self.journal = journal
        self.check_write = check_write
        self.cancelled = threading.Event()

    def run(self):
        from ..ocr.replacement import restore_backup
        try:
            backup, journal = restore_backup(self.journal, self.cancelled, check_write=self.check_write)
            self.ended.emit("Original wiederhergestellt. Die vorherige Version ist gesichert: " + str(backup))
        except UserCancelled:
            self.ended.emit("Wiederherstellung vor dem Austausch abgebrochen.")
        except Exception:
            self.ended.emit("Wiederherstellung nicht bestätigt. Nachweis, unveränderte Dateien und Zugriffsrechte prüfen; Sicherungen bleiben erhalten.")
