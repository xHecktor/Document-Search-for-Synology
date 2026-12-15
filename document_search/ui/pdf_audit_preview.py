"""Audit page selection around the shared PDF viewer, with bounded local reads."""
from .kit import TextArea
from .kit import Splitter,Button,Choice,StatusLine,tokens
from dataclasses import replace
from pathlib import Path
from PySide6.QtCore import QEvent,QObject,Qt,QTimer,QThread,Signal,QThreadPool,QSize
from PySide6.QtGui import QIcon,QPixmap
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSizePolicy
from .theme import set_margins,set_enabled,color,StatusDot,role,set_property
from .preview_pane import DocumentPreview
from .pdf_text_layer import text_layer
from .workers import Task
from ..errors import ConfigurationError,UserCancelled
from ..pdf_audit.keys import AuditConfigurationError
from .pdf_audit_messages import AuditMessage, message_text, worker_error


class AuditPreviewTexts(QObject):
    pass


class AuditPreview(QWidget):
    def __init__(self,dialog, *, deferred=False,parent=None):
        super().__init__(parent if parent is not None else dialog)
        self._build_steps=self._build(dialog)
        if not deferred:
            for _ in self.build_steps():pass

    def build_steps(self):
        return self._build_steps

    VISIBLE_KEY = 'audit-preview/visible'

    def _build(self, dialog):
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);self.dialog=dialog;self.path='';self.result=None
        yield
        self.tasks={};self.sequence=0;self.rendered=set();self.loading_pages=False
        yield
        self.setMinimumHeight(0)
        yield
        layout=QVBoxLayout(self);set_margins(layout,'flat')
        yield
        self.splitter=Splitter(orientation=Qt.Orientation.Horizontal,key='audit-preview/page-list',settings=dialog.settings);layout.addWidget(self.splitter,1)
        yield
        from .pdf_audit_pages import PageList
        self.pages=PageList(dialog)
        yield
        self.splitter.addWidget(self.pages)
        yield
        self.preview=DocumentPreview(self.splitter,inspector=True,state_key='audit-preview',settings=dialog.settings,deferred=True)
        yield from self.preview.build_steps()
        owner=dialog.parentWidget()
        while owner is not None and not hasattr(owner,'preview_control_part'):owner=owner.parentWidget()
        if owner is not None:
            self.preview.information_changed.connect(owner.preview_control_part.save_information_mode)
            self.preview.information_changed.connect(owner.preview.apply_information_mode)
            owner.preview.information_changed.connect(self.preview.apply_information_mode)
        yield
        self.preview.setMinimumWidth(320);self.detached=None;self.preview.detach_requested.connect(self.detach_preview)
        yield
        self.viewer=self.preview.pdf;self.document=self.preview.document
        yield
        self.heading=self.preview.title
        yield
        self.preview.open_requested.connect(dialog.open_preview_file)
        yield
        self.splitter.addWidget(self.preview);self.splitter.setStretchFactor(1,1)
        # Ignored size hints used to let the outer splitter make this whole
        # page narrower than the page list plus the viewer's explicit minimum.
        self.update_minimum_width(True)
        yield
        self.splitter.setSizes([self.pages.minimumWidth(),self.fontMetrics().height()*32])
        yield
        self.preview.restore_zoom(dialog.settings.value('audit-preview/zoom','page'),100)
        yield
        self.preview.zoom.currentIndexChanged.connect(lambda:self.dialog.settings.setValue('audit-preview/zoom',self.preview.zoom.currentData()))
        yield
        self.pages.row_changed.connect(self.jump)
        yield
        self.viewer.pageNavigator().currentPageChanged.connect(self.current_page)
        yield
        self.document.statusChanged.connect(self.document_ready, Qt.ConnectionType.QueuedConnection)
        yield
        trial=QHBoxLayout();self.preview.layout().addLayout(trial)
        yield
        self.trial_engine=Choice()
        yield
        from ..ocr.engines import CHOICES
        for caption,key in CHOICES:self.trial_engine.addItem(caption,key)
        yield
        self.trial_engine.setCurrentIndex(self.trial_engine.findData(dialog.config.ocr_engine))
        yield
        self.trial_engine.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        yield
        self.trial_engine.setMinimumWidth(self.fontMetrics().horizontalAdvance(AuditPreviewTexts.tr("Automatic")))
        yield
        trial.addWidget(self.trial_engine,1)
        yield
        self.trial_button=Button(AuditPreviewTexts.tr("Try OCR on this page"));trial.addWidget(self.trial_button)
        yield
        self.trial_button.clicked.connect(self.try_page)
        # The viewer keeps room for the whole trial row: longer button captions
        # (other languages) must not push the button out of the preview.
        margins=self.preview.layout().contentsMargins()
        self.preview.setMinimumWidth(max(320,trial.minimumSize().width()+margins.left()+margins.right()));self.update_minimum_width(True)
        yield
        self.trial_text=TextArea();self.trial_text.setReadOnly(True)
        yield
        self.trial_text.setPlaceholderText(AuditPreviewTexts.tr("Text of the trial recognition. The original file stays unchanged."))
        yield
        self.trial_text.setMaximumHeight(self.fontMetrics().lineSpacing()*6)
        yield
        self.preview.layout().addWidget(self.trial_text);self.trial_text.hide()
        yield
        dialog.model.marks_changed.connect(self.refresh_marks)
        yield

    def update_minimum_width(self, visible):
        minimum = self.pages.minimumWidth()
        if visible:
            minimum += self.preview.minimumWidth() + self.splitter.handleWidth()
        self.setMinimumWidth(minimum)

    def configure_visibility(self, result_splitter, action):
        self.result_splitter = result_splitter
        self.result_splitter_key = result_splitter.key
        self.restore_split_sizes = None
        self.restore_timer = QTimer(self)
        self.restore_timer.setSingleShot(True)
        self.restore_timer.timeout.connect(self.restore_visible_split)
        for region in (self.dialog.workspace_scroll.viewport(), self.result_splitter, self.splitter):
            region.installEventFilter(self)
        self.result_splitter.splitterMoved.connect(self.cancel_split_restore)
        self.splitter.splitterMoved.connect(self.cancel_split_restore)
        self.visible_result_sizes = None
        self.visible_page_sizes = None
        visible = self.dialog.settings.value(self.VISIBLE_KEY, True, type=bool)
        action.setChecked(visible)
        if not visible:
            self.set_preview_visible(False, save=False)
        action.toggled.connect(self.set_preview_visible)

    def discard_narrow_result_sizes(self, minimum):
        saved = self.dialog.settings.value(self.result_splitter_key)
        if isinstance(saved, (list, tuple)) and len(saved) == 2:
            try:
                narrow = int(saved[0]) < minimum
            except (TypeError, ValueError):
                narrow = True
            if narrow:
                self.dialog.settings.remove(self.result_splitter_key)

    def cancel_split_restore(self, *_):
        self.restore_split_sizes = None

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and self.restore_split_sizes is not None:
            self.restore_timer.start(0)
        return super().eventFilter(watched, event)

    def restore_visible_split(self):
        if self.restore_split_sizes is None or self.detached is not None:
            return
        if self.dialog.size() != self.restore_dialog_size:
            self.cancel_split_restore()
            return
        result_sizes, page_sizes = self.restore_split_sizes
        if self.result_splitter.sizes() != result_sizes:
            self.result_splitter.setSizes(result_sizes)
        if self.splitter.sizes() != page_sizes:
            self.splitter.setSizes(page_sizes)

    def set_preview_visible(self, visible, *, save=True):
        if visible:
            self.result_splitter.key = self.result_splitter_key
            self.update_minimum_width(True)
            self.preview.show()
            self.restore_dialog_size = self.dialog.size()
            self.restore_split_sizes = (
                self.visible_result_sizes or self.result_splitter._saved_sizes() or [640, 440],
                self.visible_page_sizes or self.splitter._saved_sizes() or
                [self.pages.minimumWidth(), self.preview.minimumWidth()],
            )
            self.restore_visible_split()
            if self.dialog.isVisible():
                # The workspace scrollbar can change the available width after
                # the pane and the result height handle have been laid out.
                self.restore_timer.start(0)
        else:
            self.cancel_split_restore()
            if self.dialog.isVisible():
                if self.detached is not None:
                    # Docking changes the inner and outer sizes during layout.
                    # Preserve the split from before the preview was detached.
                    self.visible_result_sizes, self.visible_page_sizes = self.detached_split_sizes
                else:
                    self.visible_result_sizes = self.result_splitter.sizes()
                    self.visible_page_sizes = self.splitter.sizes()
                self.dialog.settings.setValue(self.result_splitter_key, self.visible_result_sizes)
            if self.detached is not None:
                self.detached.close()
            self.result_splitter.key = None
            self.preview.hide()
            self.update_minimum_width(False)
            width = self.result_splitter.width() - self.result_splitter.handleWidth()
            self.result_splitter.setSizes([width - self.pages.minimumWidth(), self.pages.minimumWidth()])
        if save:
            self.dialog.settings.setValue(self.VISIBLE_KEY, visible)

    def show_result(self,result,*,first_page=1,processed=None):
        if result is None:
            self.sequence+=1;self.path='';self.result=None;self.clear();return
        previous_processed = getattr(self, 'processed', None)
        self.result=result
        self.first_page, self.processed = first_page, processed
        from .pdf_audit_dialog import protection_label
        self.refresh_marks()
        if self.path==result.path:
            if previous_processed != processed and self.document.status() == QPdfDocument.Status.Ready:
                self.document_ready(self.document.status())
            elif self.pages.count():
                self.pages.source.result = result
                self.refresh_marks()
            return
        self.path=result.path;self.sequence+=1;token=self.sequence
        self.clear();self.trial_text.clear()
        self.heading.setText(Path(result.path).name)
        #: German keeps "Seiten" for every count; %1 is the protection of the file.
        self.heading.setToolTip(AuditPreviewTexts.tr("%n page(s) · %1", "", result.pages).replace('%1', protection_label(result)))
        if result.status=='uncheckable':
            from ..pdf_audit.labels import reason_text
            self.preview.show_message(reason_text(result.reason));return
        self.preview.show_message(AuditPreviewTexts.tr("Loading the preview. Online files are not downloaded."), state='laden')
        def read(cancelled):
            from ..pdf_audit.engine import PLACEHOLDER,network_path
            from ..preview.reader import read_document_bytes
            source = Path(result.path)
            try:
                meta = source.stat(follow_symlinks=False)
                if source.is_symlink() or getattr(meta, 'st_file_attributes', 0) & PLACEHOLDER:
                    raise AuditConfigurationError('preview_placeholder')
                if network_path(source) and not allow_smb:
                    raise AuditConfigurationError('preview_smb')
                return read_document_bytes(source, cancelled, allow_missing=True)
            except FileNotFoundError:
                return None
        dialog=self.dialog
        allow_smb = self.dialog.smb.isChecked() or result.path in self.dialog.source_smb
        task=Task(token,'pdf_audit_preview',read);self.tasks[token]=task
        task.signals.completed.connect(self.loaded)
        task.signals.failed.connect(self.failed)
        task.signals.finished.connect(self.finished)
        QThreadPool.globalInstance().start(task)

    def loaded(self,token,kind,data):
        if token!=self.sequence:return
        if data is None:
            self.preview.show_message(AuditPreviewTexts.tr("File no longer exists"))
            return
        from ..preview.reader import Preview
        from ..search.models import SearchHit
        self.preview.show_details(SearchHit(Path(self.path).name,self.path,'',False,extension='pdf',size=len(data)),None,'')
        self.preview.show_preview(Preview('pdf',data),Path(self.path).name)
        from ..pdf_audit.special import hint_labels
        if self.result and (notes := hint_labels(self.result, full=True)):
            self.preview.info.update_pdf_metadata(((AuditPreviewTexts.tr("Hints"), '\n'.join(notes)),))
    def failed(self,token,kind,message,expired):
        # Refusals of the reading thread arrive as keys and are translated here.
        from ..pdf_audit.labels import error_text
        if token==self.sequence:self.preview.show_message(error_text(message))
    def finished(self,token):self.tasks.pop(token,None)
    def clear(self):
        for task in self.tasks.values():task.cancelled.set()
        self.pages.clear();self.rendered.clear();self.preview.clear_details();self.preview.show_message(self.preview.empty_message())
        buffer=getattr(self,'buffer',None)
        if buffer is not None:buffer.close();buffer.deleteLater();self.buffer=None
    def detach_preview(self):
        self.cancel_split_restore()
        if self.preview.isHidden():
            return
        if self.detached is not None:self.detached.show();self.detached.raise_();self.detached.activateWindow();return
        from .workspace_window import WorkspaceDialog
        sizes = self.splitter.sizes()
        self.detached_split_sizes = self.result_splitter.sizes(), sizes
        dialog = WorkspaceDialog(self.dialog)
        dialog.setWindowTitle(AuditPreviewTexts.tr("PDF preview"))
        dialog.resize(1050, 900)
        layout = QVBoxLayout(dialog)
        layout.addWidget(self.preview)
        self.detached = dialog
        def dock(*args):
            layout.removeWidget(self.preview)
            self.splitter.addWidget(self.preview)
            self.preview.show()
            self.splitter.setSizes(sizes)
            self.detached = None
            dialog.deleteLater()
        dialog.finished.connect(dock);dialog.show();self.preview.show()
    def close_preview(self):
        if self.detached is not None:self.detached.close()
        self.sequence+=1;self.clear()

    def document_ready(self,status):
        if status != self.document.status():return
        if status==QPdfDocument.Status.Error:
            QTimer.singleShot(0, self, lambda: self.preview.show_message(AuditPreviewTexts.tr("PDF preview not possible. Check the protection or the file format.")) if self.document.status() == QPdfDocument.Status.Error else None)
        if status!=QPdfDocument.Status.Ready or self.result is None:return
        self.pages.load(self.result,self.document.pageCount(),self.processed)
        self.refresh_marks()
        if self.pages.count():
            selected = min(self.first_page - 1, self.pages.count() - 1)
            self.pages.setCurrentRow(selected)
            self.viewer.pageNavigator().jump(selected)
        self.rendered=set(range(self.pages.count()))  # Compatibility with synthetic capture readiness.

    def refresh_marks(self):self.pages.source.refresh();self.pages.horizontalHeader().viewport().update()
    def jump(self,index):
        if index>=0:self.viewer.pageNavigator().jump(index);self.refresh_marks()
    def current_page(self,index):
        if 0<=index<self.pages.count():
            self.pages.blockSignals(True);self.pages.current_page(index);self.pages.blockSignals(False)
        self.refresh_marks()

    def try_page(self):
        dialog=self.dialog
        if dialog.worker or self.result is None or self.document.status()!=QPdfDocument.Status.Ready:return
        engine=self.trial_engine.currentData()
        
        from document_search.ui.message_dialog import MessageBox
        config=replace(dialog.config,ocr_engine=engine,ocr_languages=dialog.ocr_language.text(),ocr_pdfa=False,ocr_rotate_pages=False)
        state=getattr(getattr(dialog.parentWidget(),'tool_updates',None),'states',{}).get('abbyy')
        task=PageTrial(config,self.path,self.viewer.pageNavigator().currentPage(),dialog,
                       allow_smb=dialog.smb.isChecked(),task_digest=state.task_digest if state else '')
        dialog.worker=task
        task.text_ready.connect(lambda text:self.trial_text.setPlainText(text or AuditPreviewTexts.tr("No text recognized.")))
        task.ended.connect(lambda message:dialog.status.setText(message_text(message)));task.finished.connect(dialog.on_worker_finished)
        set_enabled(self.trial_button,False,AuditPreviewTexts.tr("The trial recognition is running."));task.finished.connect(lambda:set_enabled(self.trial_button,True))
        dialog.progress.show();dialog.progress.setRange(0,0);dialog.cancel.show();set_enabled(dialog.cancel,True)
        self.trial_text.show()
        self.trial_text.setPlainText(AuditPreviewTexts.tr("One page is recognized only in a temporary copy."))
        task.start()


class PageTrial(QThread):
    """``text_ready`` sends '' when no text was recognized; ``ended`` carries an AuditMessage."""
    text_ready=Signal(str);ended=Signal(object)
    def __init__(self,config,path,page,parent,*,allow_smb=False,task_digest=''):
        super().__init__(parent);self.config=config;self.path=path;self.page=page
        self.allow_smb=allow_smb;self.task_digest=task_digest
        import threading
        self.cancelled=threading.Event()
    def run(self):
        from ..ocr.private_temp import private_directory
        from ..ocr.discovery import probe
        from ..ocr.engines import ENGINES
        from ..preview.reader import read_document_bytes
        from ..pdf_audit.engine import PLACEHOLDER,network_path
        from PySide6.QtCore import QBuffer,QByteArray,QIODevice,QSizeF
        from PySide6.QtGui import QPdfWriter,QPainter,QPageSize
        try:
            source=Path(self.path);meta=source.stat(follow_symlinks=False)
            if source.is_symlink() or getattr(meta,'st_file_attributes',0)&PLACEHOLDER:
                raise AuditConfigurationError('trial_placeholder')
            if network_path(source) and not self.allow_smb:raise AuditConfigurationError('trial_smb')
            data=read_document_bytes(source,self.cancelled)
            with private_directory(prefix='sds-page-trial-') as folder:
                root=Path(folder);input_file=root/'page.pdf'
                document=QPdfDocument();buffer=QBuffer();buffer.setData(QByteArray(data));buffer.open(QIODevice.OpenModeFlag.ReadOnly)
                document.load(buffer)
                try:
                    if document.status()!=QPdfDocument.Status.Ready or not 0<=self.page<document.pageCount():raise AuditConfigurationError('page_unreadable')
                    size=document.pagePointSize(self.page)
                    if min(size.width(),size.height())<=0:raise AuditConfigurationError('page_format')
                    pixels=QSize(round(size.width()*2),round(size.height()*2)).boundedTo(QSize(2400,3200))
                    image=document.render(self.page,pixels)
                    if image.isNull():raise AuditConfigurationError('page_render')
                    writer=QPdfWriter(str(input_file));writer.setResolution(144)
                    writer.setPageSize(QPageSize(QSizeF(size),QPageSize.Unit.Point))
                    painter=QPainter(writer)
                    try:painter.drawImage(painter.viewport(),image)
                    finally:painter.end()
                    del writer
                finally:document.close();buffer.close()
                tools=probe(self.config,self.cancelled)
                if not tools.ready:raise ConfigurationError(tools.message)
                options={'mode':'missing','replace_source':False}
                result=ENGINES[tools.engine].process(input_file,root,self.config,tools,self.cancelled,**options)
                if result.status!='created':raise ConfigurationError(result.message)
                from pypdf import PdfReader
                text='\n'.join(page.extract_text() or '' for page in PdfReader(result.output).pages)
                self.text_ready.emit(text[:1024*1024])
                self.ended.emit(AuditMessage('trial_done'))
        except UserCancelled:self.ended.emit(AuditMessage('trial_cancelled'))
        except ConfigurationError as error:self.ended.emit(worker_error(error))
        except Exception:
            self.ended.emit(AuditMessage('trial_failed'))
