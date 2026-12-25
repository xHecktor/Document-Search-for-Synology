"""OCR of the marked files of the PDF check: check, confirm, run and show results."""


from .theme import set_enabled

import os
import sqlite3
from pathlib import Path
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QDialog
from document_search.ui.message_dialog import MessageBox
from ..pdf_audit.cache import AuditCache
from ..errors import ConfigurationError
from ..formatting import number
from ..config.settings import Config
from ..ocr.queue import OcrQueue


from .pdf_audit_workers import OcrThread
from .ocr_decision import ocr_decision, permissions_for, protected_file, retry_password


class AuditOcrTexts(QObject):
    pass


def labels():
    return {
        "text": AuditOcrTexts.tr("Searchable"),
        "partial": AuditOcrTexts.tr("Partly searchable"),
        "none": AuditOcrTexts.tr("No extractable text"),
        "uncheckable": AuditOcrTexts.tr("Not checkable"),
    }


def resume_label():
    return AuditOcrTexts.tr("Resume OCR")


def locked_reason():
    return AuditOcrTexts.tr("Cannot be changed during the check or OCR processing.")


from dataclasses import dataclass
from typing import Any

@dataclass
class AuditOcrControls:
    entry_receive_ocr: Any
    add: Any
    cache_path: Any
    cancel: Any
    clear: Any
    csv: Any
    dialog_parent: Any
    model: Any
    ocr_button: Any
    ocr_controls: Any
    ocr_deskew: Any
    ocr_destination: Any
    ocr_engine: Any
    ocr_language: Any
    ocr_mode: Any
    ocr_pdfa: Any
    ocr_probe: Any
    ocr_rotate: Any
    on_worker_finished: Any
    current_config: Any
    setup_ocr_requested: Any
    tool_updates: Any
    placement: Any
    progress: Any
    proxy: Any
    remove: Any
    selected: Any
    show_details: Any
    smb: Any
    start: Any
    status: Any


class AuditOcr:
    def __init__(self, controls, audit_state):
        self.controls = controls
        self.audit_state = audit_state
        self.queue = OcrQueue(controls.cache_path)
        self.preparing = False

    def setup_ocr(self):
        if self.controls.setup_ocr_requested is not None:
            self.controls.setup_ocr_requested()
        else:
            MessageBox.information(self.controls.dialog_parent, AuditOcrTexts.tr("Set up OCR"),
                                   AuditOcrTexts.tr("Open the optional OCR setup in the main window."))

    def begin_ocr(self, *args, probe_only=False):
        controls, model = self.controls, self.controls.model
        if self.audit_state.worker or self.preparing:
            return
        if not probe_only and controls.placement.error.text():
            controls.status.setText(controls.placement.error.text())
            return
        marked = () if probe_only else model.marked_results()
        if not marked and not probe_only:
            controls.status.setText(AuditOcrTexts.tr("Explicitly select PDF files in the check results."))
            return
        if (not probe_only and not any(model.pages_for(result) for result in marked)
                and not any(result.protection in {'password', 'certificate'} for result in marked)):
            controls.show_details()
            return
        try:
            config = self.chosen_config()
        except ConfigurationError:
            controls.status.setText(AuditOcrTexts.tr("Choose at least one language."))
            return
        scope = self.affected(marked, 'unreadable')
        mismatch = self.affected(marked, 'mismatch')
        if scope[0] or mismatch[0]:
            self.check_programs(config, marked, scope, mismatch)
        else:
            self.confirm_start(config, marked, probe_only, scope, mismatch)

    def chosen_config(self):
        controls = self.controls
        current = controls.current_config()
        return Config.from_settings(dict(
            current.to_settings(), ocr_engine=controls.ocr_engine.currentData() or current.ocr_engine,
            ocr_languages=controls.ocr_language.text().strip(), ocr_rotate_pages=controls.ocr_rotate.isChecked(),
            ocr_deskew=controls.ocr_deskew.isChecked(), ocr_pdfa=controls.ocr_pdfa.isChecked(),
            **controls.placement.values()))

    def affected(self, marked, finding):
        """Number of files and of marked pages with this finding."""
        counts = [len(set(self.controls.model.pages_for(result)) & set(getattr(result, finding))) for result in marked]
        return sum(bool(count) for count in counts), sum(counts)

    def check_programs(self, config, marked, scope, mismatch):
        """Which way of repairing the text to offer depends on the installed programs; check them on a worker."""
        from .deferred import submit
        from ..ocr.discovery import probe

        self.preparing = True
        checking = AuditOcrTexts.tr("Checking OCR programs …")
        set_enabled(self.controls.ocr_button, False, checking)
        self.controls.status.setText(checking)
        owner = self.controls.dialog_parent

        def prepared(proof):
            tools, repair_recommended = proof
            self.preparing = False
            if owner.isVisible() and not self.audit_state.worker:
                self.confirm_start(config, marked, False, scope, mismatch, tools, repair_recommended)
            self.controls.show_details()

        candidates = [
            (result.path, sorted(set(self.controls.model.pages_for(result))
                                 & (set(result.unreadable) | set(result.mismatch))))
            for result in marked if not protected_file(result)
        ]

        def unreadable_tools(cancelled):
            from dataclasses import replace
            from ..ocr.discovery import probe_tesseract
            from ..ocr.character_mapping import recommended_for
            from ..errors import UserCancelled

            tools = probe_tesseract(replace(config, ocr_engine='tesseract'), cancelled)
            if not tools.ready:
                return probe(config, cancelled), False
            candidate = next(((path, pages) for path, pages in candidates if pages), None)
            if tools.textonly_pdf and candidate and not config.ocr_pdfa:
                try:
                    path, pages = candidate
                    return tools, recommended_for(path, pages, config, tools, cancelled)
                except UserCancelled:
                    raise
                except Exception as error:
                    from .. import diagnostics
                    diagnostics.failure('ocr_font_mapping_probe', error)
            return tools, False

        submit(owner, 'ocr_decision_probe', unreadable_tools, prepared, lambda _: prepared((None, False)))

    def read_decision(self, protected, **kwargs):
        dialog = ocr_decision(self.controls.dialog_parent, protected=protected, **kwargs)
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            values = dialog.values()
            return values if accepted else None
        finally:
            dialog.deleteLater()

    def confirm_start(self, config, marked, probe_only, scope, mismatch, tools=None, repair_recommended=False):
        """``scope`` and ``mismatch`` are the results of ``affected``; ``tools`` is the program check, if one was needed."""
        controls, model = self.controls, self.controls.model
        paths = tuple(result.path for result in marked)
        options = {path: {'origin': self.audit_state.source_accounts.get(path)} for path in paths}
        protected = {}
        chosen_action = 'auto'
        if not probe_only:
            for result in marked:
                pages = model.marks.get(result.path)
                if pages is not None:
                    options[result.path]['pages'] = pages
                if result.mismatch and result.identity:
                    options[result.path].update(mismatch_pages=result.mismatch, compared_identity=result.identity)
            protected = {result.path: result for result in marked if protected_file(result) and not self.searchable(result)}
            chosen_action = self.ask(config, marked, options, protected, scope, mismatch, tools, repair_recommended)
            if chosen_action is None:
                return
        job = self.job(config, chosen_action)
        lock = None
        if not probe_only:
            lock = self.queue.try_lock()
            if lock is None:
                controls.status.setText(AuditOcrTexts.tr("Another OCR job is active."))
                return
            try:
                self.queue.save(job, ((path, self.stored_options(options[path], protected.get(path))) for path in paths))
            except (ConfigurationError, OSError, sqlite3.Error) as error:
                lock.unlock()
                controls.status.setText(AuditOcrTexts.tr("The OCR queue could not be saved. %1").replace('%1', str(error)))
                return
        self.start_worker(config, paths, job, options, lock)

    def ask(self, config, marked, options, protected, scope, mismatch, tools, repair_recommended):
        """Ask only if needed and enter the answers in ``options``; returns the way for unreadable text, ``None`` after a refusal."""
        replacing = self.controls.ocr_destination.currentData()
        form_files = sum(bool(set(self.controls.model.pages_for(result)) & set(result.form_pages)) for result in marked)
        if not (protected or scope[0] or mismatch[0] or replacing or form_files):
            return 'auto'
        engine = tools.engine if tools is not None else config.ocr_engine
        textonly = bool(tools and tools.textonly_pdf)
        values = self.read_decision(tuple(protected.values()), unreadable=scope, mismatch=mismatch, engine=engine,
                                    textonly_pdf=textonly, form_files=form_files,
                                    confirmation=self.replacement_text(config, marked) if replacing else '',
                                    attachment_files=sum(result.attachments for result in marked),
                                    replacing=replacing, repair_recommended=repair_recommended)
        if values is None:
            return None
        self.enter_answers(options, marked, protected, replacing, values)
        force = (scope[0] or mismatch[0]) and engine == 'tesseract' and not textonly
        action = values.get('unreadable_action', 'force' if force else 'auto')
        values.clear()
        return action

    @staticmethod
    def enter_answers(options, marked, protected, replacing, values):
        for path, result in protected.items():
            options[path].update(permissions_for(result, values))
        for result in marked:
            if result.form_pages and values.get('flatten_forms') and not replacing:
                options[result.path]['flatten_forms'] = True
            if result.attachments and replacing:
                options[result.path]['allow_attachment_replace'] = bool(values.get('allow_attachment_replace'))

    def searchable(self, result):
        """The automatic mode skips these files."""
        return (self.controls.ocr_mode.currentData() == 'auto' and result.status == 'text'
                and not (result.form_pages or result.scant_scan))

    def replacement_text(self, config, marked):
        """What the question before replacing the originals says about the job."""
        from ..ocr.engines import CHOICES
        from ..ocr.entry import confirmation

        controls = self.controls
        if controls.ocr_engine.currentData():
            engine = controls.ocr_engine.currentText()
        else:
            engine = {value: label for label, value in CHOICES}.get(config.ocr_engine, config.ocr_engine)
        return confirmation(marked, config, engine=engine, language=controls.ocr_language.button.text(),
                            mode=controls.ocr_mode.currentData(), mode_label=controls.ocr_mode.currentText(),
                            replace_source=controls.ocr_destination.currentData(), recycle_original=True,
                            skipped=self.audit_state.source_skipped,
                            smb=bool({result.path for result in marked} & self.audit_state.source_smb))


    def job(self, config, unreadable_action):
        """The common part of the stored queue; ``resume`` reads it."""
        controls = self.controls
        roots = controls.dialog_parent.roots
        engine_fields = {'tesseract_executable', 'ocr_executable', 'ghostscript_executable', 'paddle_runtime'}
        return dict(config={key: value for key, value in config.to_settings().items()
                            if key.startswith('ocr_') or key in engine_fields},
                    allow_smb=controls.smb.isChecked(), mode=controls.ocr_mode.currentData(),
                    replace_source=controls.ocr_destination.currentData(), skipped=self.audit_state.source_skipped,
                    unreadable_action=unreadable_action, account_id=controls.current_config().account_id,
                    roots=[roots.item(i).text() for i in range(roots.count())])

    @staticmethod
    def stored_options(options, protected):
        """The part for one file; passwords and permissions are never stored."""
        return dict(pages=options.get('pages'), protected=protected.to_dict() if protected else None,
                    origin=options.get('origin'), skip_reason=options.get('skip_reason'),
                    mismatch_pages=options.get('mismatch_pages'), compared_identity=options.get('compared_identity'),
                    flatten_forms=options.get('flatten_forms', False),
                    allow_attachment_replace=options.get('allow_attachment_replace', False))

    def resume(self):
        from ..pdf_audit.analyzer import PdfResult

        if self.audit_state.worker or (lock := self.queue.try_lock()) is None:
            return
        started = False
        try:
            job, files = self.queue.load()
            if not files:
                return
            config = Config.from_settings({**self.controls.current_config().to_settings(), **job['config']})
            options = {}
            protected = {}
            for path, entry in files:
                values = dict(pages=entry['pages']) if entry['pages'] is not None else {}
                values.update(origin=entry.get('origin'), flatten_forms=bool(entry.get('flatten_forms')),
                              allow_attachment_replace=bool(entry.get('allow_attachment_replace')))
                if entry.get('mismatch_pages') and entry.get('compared_identity'):
                    values.update(mismatch_pages=entry['mismatch_pages'], compared_identity=entry['compared_identity'])
                if entry.get('skip_reason'):
                    values['skip_reason'] = entry['skip_reason']
                elif entry['protected'] is not None and not self.queue.published_output(path):
                    protected[path] = PdfResult.from_dict(entry['protected'])
                options[path] = values
            if protected:
                values = self.read_decision(tuple(protected.values()), accept=resume_label())
                if values is None:
                    return
                for path, result in protected.items():
                    options[path].update(permissions_for(result, values))
                values.clear()
            self.start_worker(config, tuple(path for path, _ in files), job, options, lock)
            started = True
        finally:
            if not started:
                lock.unlock()

    def start_worker(self, config, paths, job, options, lock):
        owner = self.controls.dialog_parent
        runtime = getattr(owner.parentWidget(), '_runtime', None)
        dictionary = getattr(runtime, 'dictionary', None)
        from ..drive.account_writes import write_checker

        default = job.get('account_id', self.controls.current_config().account_id)
        accounts = tuple(origin['account_id'] for option in options.values()
                         if (origin := option.get('origin')) and origin.get('account_id'))
        check_write = write_checker(runtime, default, accounts=accounts) if runtime is not None else None
        self.audit_state.worker = OcrThread(
            config, paths, job['allow_smb'], owner, options=options, mode=job['mode'],
            replace_source=job['replace_source'], skipped_before=job['skipped'],
            queue=self.queue if lock else None, roots=job['roots'], queue_lock=lock,
            unreadable_action=job.get('unreadable_action', 'auto'),
            dictionary_path=dictionary.base_path if dictionary else None, check_write=check_write, account_id=default,
        )
        colors = {account.id: account.color for account in self.controls.current_config().accounts}
        for path in paths:
            origin = options.get(path, {}).get('origin') or {}
            color = colors.get(origin.get('account_id') or default)
            if color:
                self.controls.model.account_colors[path] = color
        if paths and self.controls.model.rowCount():
            from .pdf_audit_marks import FILE_COLUMN

            model = self.controls.model
            model.dataChanged.emit(model.index(0, FILE_COLUMN), model.index(model.rowCount() - 1, FILE_COLUMN))
        worker = self.audit_state.worker
        worker.password_required.connect(owner.request_ocr_password)
        if self.controls.tool_updates is not None:
            self.audit_state.worker.component_failed.connect(self.controls.tool_updates.mark_failure)
        from .pdf_audit_messages import message_text

        def show(message):
            self.controls.status.setText(message_text(message))

        self.audit_state.worker.stage.connect(show)
        self.audit_state.worker.progress.connect(self.controls.entry_receive_ocr)
        self.audit_state.worker.ended.connect(show)
        self.audit_state.worker.finished.connect(self.controls.on_worker_finished)
        self.audit_state.worker.finished.connect(owner.refresh_ocr_recovery)
        for widget in (self.controls.start, self.controls.clear, self.controls.add, self.controls.remove, self.controls.smb, self.controls.csv, self.controls.ocr_button, self.controls.ocr_probe, self.controls.ocr_language):
            set_enabled(widget, False, locked_reason())
        self.controls.cancel.show()
        set_enabled(self.controls.cancel, True, AuditOcrTexts.tr("No job that can be canceled is running."))
        self.controls.progress.show()
        self.controls.progress.setRange(0, 0)
        self.controls.status.setText(AuditOcrTexts.tr("Checking programs …"))
        set_enabled(self.controls.ocr_controls, False, locked_reason())
        owner.ocr_recovery.hide()
        if paths:
            owner.run_results.begin()
        self.audit_state.worker.start()

    def request_password(self, path):
        worker = self.audit_state.worker
        if worker is not None and not worker.cancelled.is_set():
            worker.answer_password(retry_password(self.controls.dialog_parent, path))

    def receive_ocr(self, count, total, result):
        if result:
            if getattr(self.audit_state.worker, 'queue', None) is None:
                cache = AuditCache(self.controls.cache_path)
                try:
                    cache.save_ocr(result)
                finally:
                    cache.close()
            self.controls.model.record_ocr(result)
            self.controls.dialog_parent.run_results.collect(result)
            self.controls.proxy.beginFilterChange()
            self.controls.proxy.endFilterChange(self.controls.proxy.Direction.Rows)
            from .pdf_audit_run_results import ocr_message
            self.controls.status.setText(AuditOcrTexts.tr("%1: %2").replace('%2', ocr_message(result)).replace('%1', Path(result.source).name))
        self.controls.show_details()
        self.controls.progress.setRange(0, max(total, 1))
        self.controls.progress.setValue(count)
        self.controls.progress.setFormat(AuditOcrTexts.tr("%1 of %Ln OCR file(s) processed", "", total).replace('%1', number(count)))

    def open_ocr(self):
        result = self.controls.selected()
        ocr = self.controls.model.ocr_results.get(result.path) if result else None
        if ocr and ocr.output and (os.name == 'nt'):
            try:
                from .. import external
                external.open_file(ocr.output)
            except OSError:
                self.controls.status.setText(AuditOcrTexts.tr("The OCR file cannot be opened."))
