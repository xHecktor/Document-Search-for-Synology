"""Independent PDF quality workspace with background jobs and a metadata-only cache."""
from .pdf_audit_exports import audit_exports
from .kit import Button, CheckBox, Choice, ListWidget, ProgressBar, TextField
from .kit import Form
from .theme import Splitter, ButtonRow, Segmented, Reason, LinkButton
from .kit import Form as KitForm, Table, StepCard, ButtonRow as KitButtonRow, tokens

from .theme import set_margins

from .theme import set_enabled

from datetime import datetime
import os
from pathlib import Path
import threading
from PySide6.QtCore import (Slot,
    Qt,
    QCoreApplication,
    QEvent,
    QThread,
    Signal,
    QAbstractTableModel,
    QModelIndex,
    QSortFilterProxyModel,
    QTimer,
    QItemSelectionModel,
    QObject,
)
from PySide6.QtWidgets import QDialog, QMenuBar, QMenu, QDialogButtonBox, QWidget, QSizePolicy, QVBoxLayout, QHBoxLayout, QLabel, QFileDialog, QTableView, QApplication, QAbstractItemView, QStackedWidget
from document_search.ui.message_dialog import MessageBox
from ..formatting import datetime_text
from ..pdf_audit.engine import PdfAudit, export_csv
from ..pdf_audit.cache import AuditCache
from ..errors import UserCancelled, ConfigurationError
from .. import diagnostics
from .workspace_window import WorkspaceDialog
from .pdf_audit_marks import (AuditMarks,MARK_COLUMN,FILE_COLUMN,FOLDER_COLUMN,STATUS_COLUMN,
    OCR_PAGES_COLUMN,PROTECTION_COLUMN,TOTAL_PAGES_COLUMN,NO_TEXT_COLUMN,SPARSE_COLUMN,
    SCAN_COLUMN,SOURCE_COLUMN,NOTE_COLUMN,OCR_RESULT_COLUMN,OCR_OUTPUT_COLUMN)
from ..config.settings import Config
from dataclasses import replace

from .pdf_audit_workers import AuditThread, FileAuditThread, OcrThread, RestoreThread
from .pdf_audit_model import AuditModel, AuditProxy, protection_label, status_labels


class AuditDialogTexts(QObject):
    pass


def count_pdfs(count):
    return AuditDialogTexts.tr("%Ln PDF(s)", "", count)


def count_pages(count):
    return AuditDialogTexts.tr("%Ln page(s)", "", count)

class OcrStack(QStackedWidget):
    """Inactive OCR routes must not reserve their larger form height."""
    def sizeHint(self):return self.currentWidget().sizeHint() if self.currentWidget() else super().sizeHint()
    def minimumSizeHint(self):return self.currentWidget().minimumSizeHint() if self.currentWidget() else super().minimumSizeHint()
    def heightForWidth(self,width):
        widget=self.currentWidget()
        return widget.heightForWidth(width) if widget and widget.hasHeightForWidth() else self.sizeHint().height()

@audit_exports
class PdfAuditDialog(WorkspaceDialog):
    from .latency import measured_open

    @measured_open('pdf_pruefung')
    def __init__(self,cache_path,settings,parent=None,*,config=None,defer_build=False):
        super().__init__(parent)
        from .pdf_audit_state import AuditState
        self.audit_state=AuditState()
        from ..ocr.recycle import AvailabilityCache
        self.backup_availability = AvailabilityCache()
        self._build_complete=False;self._advancing=False
        self._build_scheduled = False
        self._shown_once = False
        self._presenting = self._fit_missed = False
        self.setProperty('synchronousLayouts', True)
        self.cache_path,self.settings=cache_path,settings
        self.config=config or getattr(parent,'config',Config())
        self._opening_config = self.config
        self.worker=None;self.closing=False
        self.tool_updates=getattr(parent,'tool_updates',None)
        self.setEnabled(False)
        self.setWindowTitle(AuditDialogTexts.tr("PDF check and OCR"));self.resize(1100,780)
        from .kit import Hint
        self._loading=Hint(AuditDialogTexts.tr("Checking …"));self._loading.setParent(self);self._loading.move(16,16);self._loading.adjustSize()
        self._build_steps=self._build(cache_path,settings,parent,config)
        if not defer_build:self.finish_build()

    _BUILD_ATTRIBUTES=frozenset(['_direct_files', '_height_drag', '_results_presented', '_steps_initialized', '_syncing_placement', 'add', 'auditOcr', 'auditResults', 'auditScan', 'audit_columns', 'audit_state', 'cancel', 'clear', 'closing', 'config', 'csv', 'current_config', 'exchange', 'filters', 'ghostscript_link', 'height_scroll_timer', 'internal_ocr', 'last_check_at', 'mark_all', 'mark_input', 'mark_row', 'mark_selected', 'model', 'ocr_button', 'ocr_controls', 'ocr_deskew', 'ocr_destination', 'ocr_engine', 'ocr_language', 'ocr_mode', 'ocr_mode_explanation', 'ocr_options', 'ocr_output', 'ocr_pdfa', 'ocr_probe', 'ocr_rotate', 'ocr_route', 'ocr_setup', 'ocr_stack', 'open_file', 'open_folder', 'page_preview', 'pdfa_reason', 'placement', 'preview_menu_bar', 'progress', 'proxy', 'recycle_original', 'recycle_reason', 'remove', 'result_count', 'result_height_handle', 'result_height_splitter', 'result_splitter', 'roots', 'sections', 'setup_ocr_requested', 'smb', 'source_skipped', 'source_smb', 'start', 'status', 'table', 'tool_updates', 'unmark', 'whole_file_hint', 'worker', 'workspace', 'workspace_scroll'])

    def __getattr__(self,name):
        if name in self._BUILD_ATTRIBUTES and '_build_steps' in self.__dict__ and not self._advancing and not self._build_complete:
            self.finish_build()
            if name in self.__dict__:return self.__dict__[name]
        raise AttributeError(name)

    def advance_build(self):
        self._advancing=True
        try:
            next(self._build_steps)
            return False
        except StopIteration:
            self._build_complete=True;self._loading.hide();self.setEnabled(True)
            from .splitter_metrics import watch_splitters
            watch_splitters(self)
            if self.isVisible():self.exchange.start_polling()
            return True
        finally:self._advancing=False

    def finish_build(self):
        self._hurried=True
        while not self._build_complete:self.advance_build()

    def update_defaults(self, config):
        from ..ocr.placement import FIELDS

        previous = self._opening_config
        self._opening_config = self.config = config
        if previous == config:
            return
        if config.ocr_languages != previous.ocr_languages:
            self.ocr_language.setText(config.ocr_languages)
        if config.ocr_default_mode != previous.ocr_default_mode:
            mode = 'redo' if config.ocr_default_mode == 'redo' else 'auto'
            self.ocr_mode.setCurrentIndex(self.ocr_mode.findData(mode))
        for key, control in (('ocr_rotate_pages', self.ocr_rotate), ('ocr_deskew', self.ocr_deskew),
                             ('ocr_pdfa', self.ocr_pdfa)):
            if getattr(config, key) != getattr(previous, key):
                control.setChecked(getattr(config, key))
        for form in (self.placement, self.exchange.placement):
            form.defaults = config
        if any(getattr(config, key) != getattr(previous, key) for key in FIELDS):
            self.placement.apply_values({key: getattr(config, key) for key in FIELDS})
        for key, control in (('external_ocr_result_directory', self.exchange.result_folder),
                             ('external_ocr_patterns', self.exchange.patterns)):
            if getattr(config, key) != getattr(previous, key):
                control.setText(getattr(config, key))
        if config.external_ocr_recursive != previous.external_ocr_recursive:
            self.exchange.recursive.setChecked(config.external_ocr_recursive)
        self.refresh_option_summary()

    def schedule_build(self):
        if self._build_complete or self._build_scheduled:
            return
        self._build_scheduled = True
        QTimer.singleShot(10, self, self.build_in_idle)

    def build_in_idle(self):
        import time
        self._build_scheduled = False
        owner = self.parentWidget()
        if self._build_complete or getattr(owner, 'closing', False):
            return
        activity = getattr(owner, 'activity', None)
        if (getattr(owner, 'jobs', None) or getattr(owner, 'loading', False)
                or getattr(owner, 'prefetch_pending', False)
                or (activity and time.monotonic() - activity.last_input_at < .35)):
            self._build_scheduled = True
            QTimer.singleShot(50, self, self.build_in_idle)
            return
        started = time.monotonic()
        while not self.advance_build() and time.monotonic() - started < .008:
            pass
        self.schedule_build()

    def cancel_preparation(self):
        if not self._build_complete:
            self._build_steps.close()

    def setVisible(self, visible):
        # Qt resizes the parts before ``showEvent``; heights are fitted once, just before the first picture.
        if visible and not self.isVisible():
            self._presenting = True
        super().setVisible(visible)

    def showEvent(self, event):
        self.finish_build()
        self.setUpdatesEnabled(False)
        self._presenting = True
        super().showEvent(event)
        reopening = self._shown_once
        self._shown_once = True
        if reopening:
            self._results_presented = False

        def fit():
            if self.isVisible():
                self.refresh_ocr_recovery()
                if not self.worker and (reopening or not self.model.rows):
                    self.load_last_scan()
            self.layout().activate()
            self.fit_steps()
            self._fit_missed = False
            # A turn of its own: Qt's layout of the new window fills this one.
            QTimer.singleShot(0, self, present)

        def present():
            self._presenting = False
            if self._fit_missed:
                self.fit_steps()
            self.setUpdatesEnabled(True)
            if self.isVisible():
                self.repaint()

        QTimer.singleShot(0, self, fit)

    @property
    def settled(self):
        """Shown, and nothing is being read in the background."""
        return not self._presenting and self.worker is None and not self.exchange.reading

    def refresh_ocr_recovery(self):
        if self.isVisible() and not self.closing and not self.worker:
            owner = self.parentWidget()
            if owner is not None and hasattr(owner, 'drive'):
                self.ocr_recovery.refresh_async(owner)
            else:
                self.ocr_recovery.refresh()

    def _build(self,cache_path,settings,parent,config):
        from .pdf_audit_build import build
        yield from build(self,cache_path,settings,parent,config)

    def sync_placement(self,source,target):
        if self._syncing_placement:return
        self._syncing_placement=True
        try:target.apply_values(source.values())
        finally:self._syncing_placement=False

    def placement_changed(self):
        replacing=self.placement.values()['ocr_placement']=='replace'
        self.ocr_destination.blockSignals(True);self.ocr_destination.setCurrentIndex(1 if replacing else 0);self.ocr_destination.blockSignals(False)
        self.show_details()

    def fit_roots(self,*args):
        height=max(self.fontMetrics().height()+8,self.roots.sizeHintForRow(0))
        self.roots.setFixedHeight(height*max(1,min(6,self.roots.count()))+self.roots.frameWidth()*2)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.__dict__.get('_build_complete'):
            self.fit_visible_steps()

    @Slot(int)
    def change_ocr_route(self, index):
        visible = self.isVisible()
        if visible:
            self.setUpdatesEnabled(False)
        self.ocr_stack.setCurrentIndex(index)
        self.show_details()
        from .theme import normalize_primary_buttons
        normalize_primary_buttons(self)
        self.fit_steps()
        if visible:
            QTimer.singleShot(0, self, self.settle_ocr_route)

    @Slot()
    def settle_ocr_route(self):
        self.layout().activate()
        self.workspace.layout().activate()
        if self.ocr_stack.currentWidget() is self.exchange:
            self.exchange.fit_table()
        self.fit_steps()
        QTimer.singleShot(0, self, self.reveal_ocr_route)

    @Slot()
    def reveal_ocr_route(self):
        self.fit_steps()
        self.setUpdatesEnabled(True)
        self.repaint()

    def result_table_minimum_height(self):
        table = self.table
        return (5 * table.verticalHeader().defaultSectionSize() + table.horizontalHeader().height()
                + 2 * table.frameWidth() + table.horizontalScrollBar().sizeHint().height())

    def fit_mark_row(self, *_):
        bar = self.mark_scroller.horizontalScrollBar()
        height = self.mark_row.sizeHint().height()
        if bar.maximum() > bar.minimum():
            height += bar.sizeHint().height()
        self.mark_scroller.setFixedHeight(height)
        if self._build_complete:
            self.fit_steps()

    @Slot()
    def fit_visible_steps(self):
        """Fitting lays out every section; a hidden dialog is fitted when it is shown."""
        if self._presenting:
            self._fit_missed = True
        elif self.isVisible():
            self.fit_steps()

    def fit_steps(self):
        if getattr(self,'_fitting_steps',False):return
        self._fitting_steps=True
        try:
            if self.ocr_stack.currentWidget() is self.exchange:self.exchange.fit_cards()
            active=self.ocr_stack.currentWidget();width=max(1,self.workspace_scroll.viewport().width()-tokens.SPACE_XL*2)
            self.ocr_stack.setFixedHeight(active.heightForWidth(width) if active.hasHeightForWidth() else active.sizeHint().height())
            natural=[]
            for section in self.sections:
                section.layout().activate()
                natural.append(section.heightForWidth(width) if section.hasHeightForWidth() else section.sizeHint().height())
            table_height=self.result_table_minimum_height()
            self.table.setMinimumHeight(table_height)
            section=self.sections[1]
            overhead=section.layout().contentsMargins().top()+section.layout().contentsMargins().bottom()+section.header.sizeHint().height()+section.layout().spacing()
            for widget in (self.filters,self.mark_scroller):
                overhead+=widget.heightForWidth(width) if widget.hasHeightForWidth() else widget.sizeHint().height()
            overhead+=section.content.spacing()*2
            banner = self.run_results.banner
            if not banner.isHidden():
                overhead += banner.sizeHint().height() + section.content.spacing()
            self.minimum_result_height=overhead+table_height
            if not self._steps_initialized:
                try:self.result_height_wish=int(self.settings.value('audit/result-height')) if self.settings.contains('audit/result-height') else None
                except (TypeError,ValueError):self.result_height_wish=None
                self._steps_initialized=True
            self.default_result_height=max(self.minimum_result_height,self.workspace_scroll.viewport().height()-natural[0]-natural[2]-tokens.SPACE_M*2-self.result_height_splitter.handleWidth())
            height=max(self.minimum_result_height,self.result_height_wish or self.default_result_height) if section.expanded else natural[1]
            section.setFixedHeight(height)
            self.result_height_splitter.setFixedHeight(height+(self.result_height_splitter.handleWidth() if section.expanded else 0))
            self.result_height_handle.setVisible(section.expanded)
            for index in (0,2):self.sections[index].setFixedHeight(natural[index])
            self.workspace.layout().activate()
            QCoreApplication.sendPostedEvents(self.workspace_scroll, QEvent.Type.LayoutRequest)
        finally:self._fitting_steps=False

    def set_result_height(self,height):
        self.result_height_wish=max(self.minimum_result_height,int(height))
        self.settings.setValue('audit/result-height',self.result_height_wish);self.fit_steps()

    def scroll_height_drag(self):
        if self._height_drag is None:return
        point=self.result_height_handle.mapFromGlobal(self._height_drag['point'])
        area=self.workspace_scroll;local=area.viewport().mapFromGlobal(self._height_drag['point'])
        edge=local.y()-area.viewport().height()+28
        if edge>0:
            distance=min(40,6+edge//2);bar=area.verticalScrollBar();old=bar.value()
            self.set_result_height(self.sections[1].height()+distance)
            bar.setValue(old+distance)
            self._height_drag['height']=self.sections[1].height();self._height_drag['y']=self._height_drag['point'].y();self._height_drag['scroll']=bar.value()

    def eventFilter(self,watched,event):
        if (self.__dict__.get('_build_complete') and watched is self.workspace_scroll.viewport()
                and event.type() == QEvent.Type.Resize):
            self.fit_visible_steps()
        if watched is getattr(self,'result_height_handle',None):
            if event.type()==QEvent.Type.MouseButtonDblClick:
                self._height_drag=None;self.height_scroll_timer.stop();self.result_height_wish=None;self.settings.remove('audit/result-height');self.fit_steps();return True
            if event.type()==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
                self._height_drag=dict(point=event.globalPosition().toPoint(),y=event.globalPosition().y(),height=self.sections[1].height(),scroll=self.workspace_scroll.verticalScrollBar().value());self.height_scroll_timer.start();return True
            if event.type()==QEvent.Type.MouseMove and self._height_drag is not None:
                self._height_drag['point']=event.globalPosition().toPoint()
                change=event.globalPosition().y()-self._height_drag['y']+self.workspace_scroll.verticalScrollBar().value()-self._height_drag['scroll']
                self.set_result_height(self._height_drag['height']+change);return True
            if event.type()==QEvent.Type.MouseButtonRelease:
                self._height_drag=None;self.height_scroll_timer.stop();return True
            if event.type()==QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Up,Qt.Key.Key_Down):
                self.set_result_height(self.sections[1].height()+(24 if event.key()==Qt.Key.Key_Down else -24));return True
        return super().eventFilter(watched,event)

    def step_toggled(self,index,expanded):
        self.fit_steps()

    def clear_cache(self):
        if self.worker:return
        if MessageBox.question(self,AuditDialogTexts.tr("Delete saved checks"),
                AuditDialogTexts.tr("Delete check states and OCR marks? PDF files, OCR outputs and backups are kept."),
                MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)==MessageBox.StandardButton.Yes:
            self.begin(clear=True)

    def page_mode_changed(self,*args):
        self.model.page_mode=self.ocr_mode.currentData()
        from ..ocr.options import mode_help
        self.ocr_mode_explanation.setText(mode_help(self.model.page_mode))
        if self.model.rows:self.model.dataChanged.emit(self.model.index(0,OCR_PAGES_COLUMN),self.model.index(len(self.model.rows)-1,OCR_PAGES_COLUMN))
        self.show_details()

    @Slot()
    def refresh_ocr_languages(self):
        states = self.tool_updates.states if self.tool_updates is not None else {}
        self.ocr_language.set_engine(self.ocr_engine.currentData() or self.config.ocr_engine, states)

    def refresh_option_summary(self,*args):
        if not hasattr(self,'ocr_options'):return
        from ..ocr.options import summary
        config=getattr(self.parent(),'config',self.config);self.config=config
        updates=getattr(self.parent(),'tool_updates',None)
        states=updates.states if updates else {}
        self.ocr_language.set_engine(self.ocr_engine.currentData() or config.ocr_engine,states)
        ghostscript=states.get('ghostscript')
        ready=bool(ghostscript and ghostscript.functional)
        self.ocr_pdfa.blockSignals(True)
        if not ready:self.ocr_pdfa.setChecked(False)
        set_enabled(self.ocr_pdfa,ready,AuditDialogTexts.tr("PDF/A requires a function-tested Ghostscript."))
        self.ocr_pdfa.blockSignals(False);self.ghostscript_link.setVisible(not ready)
        engine=self.ocr_engine.currentData() or config.ocr_engine
        job=replace(config,ocr_rotate_pages=self.ocr_rotate.isChecked(),ocr_deskew=self.ocr_deskew.isChecked(),ocr_pdfa=self.ocr_pdfa.isChecked())
        self.ocr_options.setText(summary(job,engine));self.ocr_options.setVisible(engine=='abbyy')

    def setup_ghostscript(self):
        parent=self.parentWidget()
        if parent is not None and hasattr(parent,'edit_settings'):
            parent.edit_settings('programs')
            dialog=parent.settings_dialog
            if dialog is not None and dialog.components is not None:
                dialog.components.table.setCurrentCell(dialog.components.keys.index('ghostscript'),0)

    def open_processing_settings(self):
        parent=self.parent()
        if parent is not None and hasattr(parent,'edit_settings'):
            parent.edit_settings('processing')
            self.refresh_option_summary()

    def filter_results(self,status=None):
        if isinstance(status,str):self.proxy.choose(status)
        if hasattr(self,'filters'):self.filters.rebuild()
        self.refresh_result_count()

    def refresh_result_count(self):
        self.result_count.setText(AuditDialogTexts.tr("%1 shown · %2 checked / saved")
                                  .replace('%2', str(self.model.rowCount())).replace('%1', str(self.proxy.rowCount())))

    def choose_root(self):
        root = QFileDialog.getExistingDirectory(self, AuditDialogTexts.tr("Choose a folder with PDFs"))
        if root and root not in [
            self.roots.item(i).text() for i in range(self.roots.count())
        ]:
            self.roots.addItem(root)

    def reject(self):
        if not self._build_complete:
            return super().reject()
        if self.exchange.stop_polling():
            self.closing=True;return
        if self.worker:
            self.closing = True
            self.pause()
            return
        self.closing = False
        self.result_splitter.save()
        self.page_preview.close_preview()
        self.settings.setValue("pdf_columns_0370", self.table.horizontalHeader().saveState())
        self.settings.setValue('ocr-result-column-0420', True)
        self.settings.sync()
        super().reject()

    def open_section(self, index):
        section = self.sections[index]
        section.set_expanded(True)
        section.toggle.setFocus()
        QTimer.singleShot(0, self, lambda: self.workspace_scroll.ensureWidgetVisible(section.toggle))

    def present_results(self):
        # Only the transition to a new loaded/finished scan adjusts disclosure.
        # Selection/filter updates never override the user's manual decisions.
        if self._results_presented:
            return
        self._results_presented = True
        self.sections[0].set_expanded(False)
        self.sections[1].set_expanded(True)
        self.sections[2].set_expanded(self.height() >= 620)

    def show_details(self, *args):
        indices = self.table.selectionModel().selectedRows()
        marked=self.model.marked_results();pages=sum(len(self.model.pages_for(result)) for result in marked)
        engine={None:AuditDialogTexts.tr("Default"),'auto':AuditDialogTexts.tr("Automatic"),'paddleocr':'PaddleOCR','tesseract':'Tesseract','abbyy':'ABBYY'}[self.ocr_engine.currentData()]
        values=[engine,self.ocr_mode.currentText(),
                AuditDialogTexts.tr("Replace original") if self.ocr_destination.currentData() else AuditDialogTexts.tr("OCR copy")]
        if hasattr(self,'ocr_route') and self.ocr_route.currentData()=='external':values=[AuditDialogTexts.tr("External via exchange folder")]
        if hasattr(self,'exchange'):
            ready=sum(bool(job['ready']) for job in self.exchange.jobs)
            if ready:values.append(AuditDialogTexts.tr("%n external job(s) ready", "", ready))
        self.sections[2].set_title(AuditDialogTexts.tr("OCR · %1 · %2").replace('%2', count_pages(pages)).replace('%1', count_pdfs(len(marked))))
        self.sections[2].toggle.setToolTip(' · '.join(values))
        roots=[self.roots.item(index).text() for index in range(self.roots.count())]
        folders=', '.join(Path(root).name for root in roots[:2])+(' …' if len(roots)>2 else '')
        title=[AuditDialogTexts.tr("Select and check PDF files")]
        if folders:title.append(folders)
        if self.last_check_at:
            stamp = self.last_check_at
            shown = datetime_text(stamp) if isinstance(stamp, datetime) else stamp
            title += [count_pdfs(len(self.model.rows)), shown]
        self.sections[0].set_title(' · '.join(title))
        whole=(self.ocr_engine.currentData() or self.config.ocr_engine)=='abbyy'
        custom=any(self.model.marks.get(result.path) is not None for result in marked)
        if hasattr(self,'whole_file_hint'):
            self.whole_file_hint.setText(AuditDialogTexts.tr("ABBYY processes whole files. The adjusted page selection is not applied.") if whole and custom else '')
            self.whole_file_hint.setVisible(whole and custom)
        self.result_count.setText(AuditDialogTexts.tr("%1 shown · %2 marked · %3").replace('%3', count_pages(pages))
                                  .replace('%2', count_pdfs(len(marked))).replace('%1', str(self.proxy.rowCount())))
        self.run_results.update_check_count()
        if hasattr(self,'mark_all'):self.mark_all.setToolTip(AuditDialogTexts.tr("Mark all %Ln shown PDF(s)", "", self.proxy.rowCount()))
        pdf_count = count_pdfs(len(marked))
        page_count = count_pages(pages)
        self.ocr_button.setText(AuditDialogTexts.tr("Start OCR (%1, %2)").replace('%2', page_count).replace('%1', pdf_count))
        unreadable = sum(len(set(self.model.pages_for(result)) & (set(result.unreadable) | set(result.mismatch))) for result in marked)
        note = AuditDialogTexts.tr("Marked: %1 · %2, %3 of them with unreadable text")
        if pages:
            from ..ocr import capacity, timing
            workers = capacity.chosen(self.config)
            seconds = (timing.estimate(pages - unreadable, workers, route='ocr')[0]
                       + timing.estimate(unreadable, workers, route='overlay')[0])
            note = (AuditDialogTexts.tr("Marked: %1 · %2, %3 of them with unreadable text · probably %4")
                    .replace('%4', timing.duration_text(seconds)))
        self.ocr_start_row.note.setText(note.replace('%3', str(unreadable)).replace('%2', page_count).replace('%1', pdf_count))
        self.ocr_start_row.note.setVisible(bool(marked))
        if hasattr(self,'placement') and marked and self.placement.source!=Path(marked[0].path):self.placement.set_source(marked[0].path)
        preparing = hasattr(self, 'auditOcr') and self.auditOcr.preparing
        if not marked:
            reason = AuditDialogTexts.tr("First mark PDFs for this action.")
        elif not pages and not any(result.protection in {'password', 'certificate'} for result in marked):
            reason = (AuditDialogTexts.tr("All marked PDFs are already searchable") if all(result.status == 'text' for result in marked)
                      else AuditDialogTexts.tr("None of the marked pages is selected for this OCR method."))
        elif self.worker or preparing:
            reason = AuditDialogTexts.tr("A check or OCR processing is running.")
        else:
            reason = self.placement.error.text() if hasattr(self, 'placement') else ''
        set_enabled(self.ocr_button, not reason, reason)
        from .replacement_policy import show_backup_description
        replacing=bool(self.ocr_destination.currentData())
        self.recycle_original.setVisible(replacing);self.recycle_reason.setVisible(False)
        if replacing:
            show_backup_description(self.recycle_original, (result.path for result in marked), self.backup_availability)
        if self.run_results.active():
            return
        if not indices:self.page_preview.show_result(None);return
        result=self.selected()
        if result is not None:self.page_preview.show_result(result)

    @Slot(str)
    def request_ocr_password(self, path):
        self.auditOcr.request_password(path)

    @Slot()
    def select_direct_results(self):
        self.auditScan.select_direct_results()

    @Slot(int, object)
    def receive_comparison(self, row, result):
        if row >= len(self.model.rows) or self.model.rows[row].path != result.path:
            return
        self.model.rows[row] = result
        self.model.dataChanged.emit(self.model.index(row, 0), self.model.index(row, self.model.columnCount() - 1))
        self.show_details()

    def open_preview_file(self):
        if self.run_results.active():
            self.run_results.open_file()
        else:
            self.open_selected(False)

    def _controls(self, control_type):
        from .main.window_exports import window_controls
        return window_controls(self, control_type)
