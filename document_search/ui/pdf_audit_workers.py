"""Independent PDF quality workspace with background jobs and a metadata-only cache."""

from dataclasses import replace

from pathlib import Path
import threading
from PySide6.QtCore import QThread, Signal
from ..pdf_audit.engine import PdfAudit, export_csv
from ..pdf_audit.cache import AuditCache, signature
from ..errors import UserCancelled, ConfigurationError
from .. import diagnostics
from .pdf_audit_messages import AuditMessage, worker_error

class AuditThread(QThread):
    """``ended`` and ``stage`` carry AuditMessage objects; pdf_audit_messages.message_text shows them."""
    progress = Signal(int, int, object)
    ended = Signal(object)
    snapshot_loaded = Signal(object)
    comparison_updated = Signal(int, object)
    stage = Signal(object)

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
        self.save_note = AuditMessage("paused")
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
            self.stage.emit(AuditMessage('compare_progress', (count, total)))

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
                    self.ended.emit(AuditMessage("load_empty"))
                else:
                    from datetime import datetime
                    from ..pdf_audit.analyzer import ALGORITHM
                    date = datetime.fromtimestamp(snapshot['saved_at'])
                    state = AuditMessage("state_complete" if snapshot['complete'] else "state_incomplete")
                    self.ended.emit(AuditMessage("loaded" if snapshot['algorithm'] == ALGORITHM else "loaded_outdated",
                                                 (date, state, len(snapshot['results']), snapshot['total'])))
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
                            self.save_note = AuditMessage("paused_saved", (stored, scanned))
                        except Exception as error:
                            diagnostics.failure("pdf_audit_save", error)
                            self.save_note = AuditMessage("paused_unsaved")
                        finally:
                            cache.close()
            if self.export:
                self.ended.emit(AuditMessage("exported"))
            elif self.clear:
                self.ended.emit(AuditMessage("cleared"))
            else:
                cached = sum(r.cached for r in results)
                self.ended.emit(AuditMessage("scanned", (len(results), cached, len(results) - cached)))
        except UserCancelled:
            self.ended.emit(self.save_note)
        except ConfigurationError as error:
            self.ended.emit(worker_error(error))
        except Exception as error:
            diagnostics.failure("pdf_audit", error)
            self.ended.emit(AuditMessage("check_failed"))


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
                        result=PdfResult(path,'uncheckable',reason='not_local')
                    elif network_path(source) and path not in self.smb_paths:
                        result=PdfResult(path,'uncheckable',reason='smb_not_confirmed')
                    else:
                        identity = signature(info, source)
                        result = cache.get(source, identity)
                        if result is None:
                            result = isolated_analysis(source, self.cancelled)
                            if signature(source.stat(follow_symlinks=False), source) != identity:
                                result = PdfResult(path, 'uncheckable', reason='changed')
                            elif result.status != 'uncheckable':
                                result = replace(result, identity=identity)
                                cache.put(result, identity)
                except OSError:result=PdfResult(path,'uncheckable',reason='unreachable')
                results.append(result)
                self.progress.emit(count,len(self.paths),result)
            self.loaded.emit()
            self.compare(results)
            self.ended.emit(AuditMessage('selection_done', count=len(self.paths)))
        except UserCancelled:self.ended.emit(AuditMessage('selection_cancelled'))
        except Exception as error:
            diagnostics.failure('pdf_selection',error);self.ended.emit(AuditMessage('selection_failed'))
        finally:
            if cache is not None:
                cache.close()


class OcrThread(QThread):
    progress = Signal(int, int, object)
    ended = Signal(object)
    stage = Signal(object)
    # The reason may be an error; the receiver turns it into text in the GUI thread.
    component_failed = Signal(str,object)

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
        from ..ocr.engine import OcrResult, SKIPPED
        from ..ocr.engines import ENGINES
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
                                            reason='published'))
                        continue
                skip_reason = self.options.get(path, {}).get('skip_reason')
                if skip_reason:
                    # The message stays empty: pdf_audit_run_results.ocr_message shows the reason.
                    collected(OcrResult(path, status=SKIPPED, reason=skip_reason))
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
                            collected(OcrResult(path,status=SKIPPED,pages=info.pages,mode='auto',reason='searchable'));continue
                    except OSError:pass
                paths.append(path)
            if self.paths and not paths:
                self.ended.emit(AuditMessage('ocr_done', (created, skipped, errors)));return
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
                self.ended.emit(AuditMessage('ocr_languages', (tools.message, ', '.join(tools.languages))));return
            self.progress.emit(count,total,None)
            for path in paths:
                if self.cancelled.is_set():raise UserCancelled()
                position = count + 1
                self.stage.emit(AuditMessage('ocr_file', (position, total, '')))
                def progress(text):
                    self.stage.emit(AuditMessage('ocr_file', (position, total, text)))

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

                    failure = result.message
                    self.component_failed.emit('paddleocr', result.message)
                    progress(AuditMessage('paddle_failed_checking', (failure,)))
                    fallback = probe_tesseract(self.config, self.cancelled)
                    if fallback.ready:
                        diagnostics.event('ocr_engine_fallback', requested='paddleocr', selected='tesseract')
                        progress(AuditMessage('paddle_fallback'))
                        result = recognize(fallback)
                        # pdf_audit_run_results.ocr_message composes the displayed text.
                        result = replace(result, fallback=(failure, 'tesseract'))
                    else:
                        result = replace(result, message=fallback.message, fallback=(failure, ''))
                collected(result, origin)
            self.ended.emit(AuditMessage('ocr_done_cancelling' if self.cancelled.is_set() else 'ocr_done', (created, skipped, errors)))
        except UserCancelled:
            self.ended.emit(AuditMessage('ocr_cancelled'))
        except ConfigurationError as error:
            if running_engine:self.component_failed.emit('ocrmypdf' if running_engine=='tesseract' else running_engine,error)
            self.ended.emit(worker_error(error))
        except Exception as error:
            diagnostics.failure('ocr',error);self.ended.emit(AuditMessage('ocr_failed'))
        finally:
            self._password = None
            self.options.clear()
            if self.queue_lock is not None:
                self.queue_lock.unlock()



class RestoreThread(QThread):
    ended = Signal(object)

    def __init__(self, journal, parent=None, *, check_write=None):
        super().__init__(parent)
        self.journal = journal
        self.check_write = check_write
        self.cancelled = threading.Event()

    def run(self):
        from ..ocr.replacement import restore_backup
        try:
            backup, journal = restore_backup(self.journal, self.cancelled, check_write=self.check_write)
            self.ended.emit(AuditMessage("restored", (str(backup),)))
        except UserCancelled:
            self.ended.emit(AuditMessage("restore_cancelled"))
        except Exception as error:
            diagnostics.failure('pdf_restore', error)
            self.ended.emit(AuditMessage("restore_failed"))
