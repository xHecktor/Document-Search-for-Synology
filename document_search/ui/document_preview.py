"""Compose independent preview parts; public aliases preserve caller contracts."""
from .layout_store import legacy_layout
from .kit import Button, ProgressBar, Tabs, tokens
from PySide6.QtCore import QObject, Qt,Signal,Slot,QSettings,QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QStackedWidget, QSizePolicy
from .field_dialog import FieldDialog
from .theme import set_margins,set_enabled
from .kit import Splitter,Section,PaneHeader
from .preview.toolbar import PreviewToolbar
from .preview.pdf_view import PdfView,PdfControls
from .preview.text_view import TextView
from .preview.image_view import ImageView
from .preview.details import PreviewDetails
from .preview.content import PreviewContent,ContentControls
from .main.exports import forward




class PreviewTexts(QObject):
    pass


class PreviewNotice(QLabel):
    """Preserve QLabel's text API while reserving space only for a real notice."""
    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))

    def clear(self):
        self.setText('')


class DocumentPreview(QWidget):
    @staticmethod
    def empty_message():
        return PreviewTexts.tr("No file selected.\nClick a result to load its preview.")
    state_changed=Signal(str)
    snippet_requested=Signal(int)
    detach_requested=Signal()
    full_requested=Signal()
    full_cancelled=Signal()
    mapping_requested=Signal()
    open_requested=Signal()
    information_changed=Signal(str)
    def __init__(self,parent=None,*,inspector=True,state_key='main-preview',settings=None, deferred=False, owner=None):
        """``owner``: window whose settings apply, if ``parent`` is only the container inside it."""
        super().__init__(parent)
        self._preview_ready = False
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self.apply_preview_resize)
        self._build_steps=self._build(owner or parent,inspector,state_key,settings)
        if not deferred:
            for _ in self.build_steps():pass

    def build_steps(self):
        return self._build_steps

    def _build(self, parent,inspector,state_key,settings):
        self.display_settings=settings or getattr(parent,'layout_settings',None) or legacy_layout()
        yield
        self.display_key=state_key+'/pdf-display';self.inspector=inspector
        self.information_mode=self.display_settings.value('preview_information',getattr(getattr(parent,'config',None),'preview_information','beside'))
        yield
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(tokens.SPACE_S)
        yield
        from .header_labels import elide_header
        self.pane_header=elide_header(PaneHeader(PreviewTexts.tr("Preview")));self.title=self.pane_header.title;self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.pane_header.setObjectName("previewHeader")
        self.title.setObjectName("previewTitle")
        yield
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);self.pane_header.layout().setStretchFactor(self.title,1);self.pane_header.detail.hide();layout.addWidget(self.pane_header)
        yield
        self.setMinimumWidth(max(220,self.fontMetrics().horizontalAdvance(PreviewTexts.tr("Whole page"))+120))
        yield
        self.tools=PreviewToolbar(self,settings=self.display_settings,display_key=self.display_key,inspector=inspector,deferred=True)
        yield from self.tools.build_steps()
        yield
        margins = self.pane_header.layout().contentsMargins()
        self.tools.row.setContentsMargins(margins.left(), 0, margins.right(), 0)
        layout.addLayout(self.tools.row)
        yield
        self.toolbar=self.tools.toolbar
        yield
        self.hand_action=self.tools.hand_action
        yield
        self.text_action=self.tools.text_action
        yield
        self.zoom_out=self.tools.zoom_out
        yield
        self.zoom_in=self.tools.zoom_in
        yield
        self.zoom_percent=self.tools.zoom_percent
        yield
        self.zoom=self.tools.zoom
        yield
        self.previous=self.tools.previous
        yield
        self.next=self.tools.next
        yield
        self.page_input=self.tools.page_input
        yield
        self.page_indicator=self.tools.page_indicator
        yield
        self.local_search=self.tools.local_search
        yield
        self.match_previous=self.tools.match_previous
        yield
        self.match_next=self.tools.match_next
        yield
        self.match_counter=self.tools.match_counter
        yield
        self.find_action=self.tools.find_action
        yield
        self.details_button=self.tools.details_button
        yield
        self.detach_action=self.tools.detach_action
        yield
        self.text_wrap=self.tools.text_wrap
        yield
        self.font_size=self.tools.font_size
        yield
        self.pdf_display=self.tools.pdf_display
        yield
        self.pdf_display_action=self.tools.pdf_display_action
        yield
        self.open_action=self.tools.open_action
        yield
        self.tool_menu_button=self.tools.tool_menu_button
        yield
        self.image_controls=self.tools.image_controls
        yield
        self.text_controls=self.tools.text_controls
        yield
        self.populate_tools=self.tools.populate_tools
        yield
        self.notice=PreviewNotice();self.notice.hide();self.notice.setWordWrap(True);self.notice.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Maximum);layout.addWidget(self.notice)
        yield
        self.stack=QStackedWidget();self.stack.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Ignored)
        self.stack.setMinimumHeight(4 * self.fontMetrics().lineSpacing())
        self.message=QLabel(self.empty_message());self.message.setWordWrap(True);self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        yield
        from .preview.table_view import TableView
        self.csv_part=TableView(self);self.csv_table=self.csv_part.widget
        yield
        self.text_part=TextView(self);self.text=self.text_part.text
        yield
        self.pdf_part=PdfView(PdfControls(**{name:getattr(self,name) for name in PdfControls.__annotations__}),self)
        yield
        self.pdf=self.pdf_part.pdf;self.document=self.pdf_part.document;self.search_model=self.pdf_part.search_model
        yield
        self.image_part=ImageView(self);self.image_view=self.image_part.view;self.image=self.image_view.canvas
        yield
        for widget in (self.message,self.text,self.pdf,self.image_view,self.csv_table):self.stack.addWidget(widget)
        yield
        self.info=PreviewDetails(self.title,settings=self.display_settings,parent=self);self.details=self.info.widget
        yield
        self._pdf_metadata_timer = QTimer(self)
        self._pdf_metadata_timer.setSingleShot(True)
        self._pdf_metadata_timer.setInterval(20)
        self._pdf_metadata_timer.timeout.connect(self.apply_pdf_metadata)
        self.pdf_part.metadata_ready.connect(self.schedule_pdf_metadata)
        yield
        self.snippet_title=self.info.snippet_title
        yield
        self.snippet=self.info.snippet
        yield
        self.snippet_counter=self.info.snippet_counter
        yield
        self.snippet_previous=self.info.snippet_previous
        yield
        self.snippet_next=self.info.snippet_next
        yield
        self.metadata=self.info.metadata
        yield
        self.metadata_scroll=self.details
        yield
        self.preview_frame=Section('');self.preview_frame.layout().setContentsMargins(0,0,0,0);self.preview_frame.add(self.stack, 1)
        self.preview_frame.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Ignored)
        yield
        self.splitter=Splitter(orientation=Qt.Orientation.Horizontal,key=state_key+'/details',settings=self.display_settings)
        yield
        self.splitter.addWidget(self.preview_frame);self.splitter.addWidget(self.details);self.splitter.set_default_sizes([700,300]);self.splitter.setStretchFactor(0,1);self.splitter.setStretchFactor(1,0);self._clamping_details=False;self.splitter.splitterMoved.connect(lambda *_:self.clamp_details())
        yield
        saved=self.display_settings.value(self.splitter.key,[700,300]);self._details_width=int(saved[1]) if isinstance(saved,(list,tuple)) and len(saved)>1 else 300
        yield
        self.splitter.splitterMoved.connect(lambda *_:setattr(self,'_details_width',self.splitter.sizes()[1]) if self.width()>=720 and self.tabs.isHidden() else None)
        yield
        self.tabs=Tabs();self.tabs.hide();layout.addWidget(self.tabs,1);layout.addWidget(self.splitter,1)
        yield
        self.online_controls = QWidget()
        yield
        online_layout = QVBoxLayout(self.online_controls)
        yield
        set_margins(online_layout, 'flat')
        yield
        self.online_notice = QLabel()
        yield
        self.online_notice.setWordWrap(True)
        yield
        self.online_notice.setTextFormat(Qt.TextFormat.PlainText)
        yield
        online_layout.addWidget(self.online_notice)
        yield
        self.full_preview_button = Button(PreviewTexts.tr("Load full preview"))
        yield
        self.full_preview_button.clicked.connect(self.full_requested.emit)
        yield
        online_layout.addWidget(self.full_preview_button)
        yield
        self.preview_mapping_button = Button(PreviewTexts.tr("Check path mapping"))
        yield
        self.preview_mapping_button.clicked.connect(self.mapping_requested.emit)
        yield
        online_layout.addWidget(self.preview_mapping_button)
        yield
        self.online_progress = ProgressBar()
        yield
        self.online_progress.setRange(0, 0)
        yield
        self.online_progress.setTextVisible(False)
        yield
        online_layout.addWidget(self.online_progress)
        yield
        self.full_cancel_button = Button(PreviewTexts.tr("Cancel preview"))
        yield
        self.full_cancel_button.clicked.connect(self.full_cancelled.emit)
        yield
        online_layout.addWidget(self.full_cancel_button)
        yield
        layout.addWidget(self.online_controls)
        yield
        self.online = False
        yield
        yield
        self.preview_layout = "right"
        yield
        self.content=PreviewContent(ContentControls(**{name:getattr(self,name) for name in ContentControls.__annotations__}),settings=self.display_settings,display_key=self.display_key,parent=self)
        self.set_online(False)
        yield
        self.content.clear_requested.connect(self.pdf_part.clear);self.content.clear_requested.connect(self.text_part.clear);self.content.clear_requested.connect(self.image_part.clear)
        yield
        self.tools.csv_display.currentIndexChanged.connect(self.csv_display_changed)
        yield
        self.content.table_requested.connect(self.load_table)
        yield
        self.content.pdf_requested.connect(self.pdf_part.load);self.content.text_requested.connect(self.load_text);self.content.image_requested.connect(self.image_part.load)
        yield
        self.content.resize_requested.connect(self.image_part.resize);self.content.mark_requested.connect(self.mark_text)
        yield
        self.content.state_changed.connect(self.state_changed.emit);self.content.page_changed.connect(self.pdf_part.update_page_indicator)
        yield
        self.content.toolbar_changed.connect(self.tools.refresh_document)
        self.content.document_cleared.connect(self.reset_match_counter)
        self.content.document_shown.connect(self.document_shown)
        self.content.state_changed.connect(self.check_unavailable_document)
        yield
        self.pdf_part.state_changed.connect(self.content.set_state);self.pdf_part.message_requested.connect(lambda message,state:self.content.show_message(message,state=state))
        yield
        self.pdf_part.display_requested.connect(self.content.pdf_display_changed);self.pdf_part.text_layer_changed.connect(self.content.text_layer_changed)
        yield
        self.pdf_part.toolbar_changed.connect(self.tools.refresh_document)
        yield
        self.pdf_part.matches_changed.connect(self.present_pdf_matches)
        self.pdf_part.search_model.finished.connect(self.pdf_search_finished)
        self.text_part.matches_changed.connect(self.present_text_matches)
        self.csv_part.matches_changed.connect(self.present_table_matches)
        yield
        self.info.snippet_requested.connect(self.snippet_requested.emit)
        self.info.terms_changed.connect(self.set_preview_terms)
        self.info.document_move_requested.connect(self.move_match)
        self.info.snippet_changed.connect(self.sync_nas_navigation)
        yield
        self.info.visibility_changed.connect(lambda visible:self.toggle_details(visible and self.details_button.isChecked()))
        yield
        self.info.toolbar_changed.connect(self.tools.refresh_document)
        yield
        self.pdf.layoutChanged.connect(self.tools.sync_layout)
        yield
        self.tools.layout_requested.connect(self.pdf_part.set_layout);self.tools.rotation_requested.connect(self.pdf_part.rotate)
        yield
        self.tools.tool_requested.connect(self.pdf.set_tool);self.tools.zoom_delta.connect(self.change_zoom);self.tools.zoom_requested.connect(self.manual_zoom)
        yield
        self.tools.zoom_mode_changed.connect(lambda mode,percent:self.apply_zoom());self.tools.page_delta.connect(self.pdf_part.jump);self.tools.page_requested.connect(self.pdf.go_to)
        yield
        self.tools.query_requested.connect(self.document_query_changed);self.tools.match_requested.connect(self.move_match)
        yield
        self.tools.image_requested.connect(self.image_part.action);self.tools.wrap_requested.connect(self.text.set_wrap);self.tools.font_requested.connect(self.text.set_font_size)
        yield
        self.tools.display_requested.connect(self.content.pdf_display_changed);self.tools.open_requested.connect(self.open_requested.emit);self.tools.detach_requested.connect(self.detach_requested.emit)
        yield
        self.tools.focus_content.connect(lambda:self.stack.currentWidget().setFocus())
        yield
        self.details_button.toggled.connect(self.toggle_details)
        yield
        self.pdf.search_requested.connect(self.tools.focus_document_search);self.pdf.match_requested.connect(self.move_match)
        yield
        self.pdf.toolChanged.connect(lambda tool:self.hand_action.setChecked(tool=='hand') or self.text_action.setChecked(tool=='text'))
        yield
        self.image_part.zoom_changed.connect(self.tools.sync_image_zoom)
        yield
        self.apply_zoom();self.show_message(self.message.text());self.clear_details()
        yield
        from .preview_input import PreviewInput
        self.input_routing=PreviewInput(self)
        self._preview_ready = True
        QTimer.singleShot(0, self, self.apply_preview_resize)
        yield

    def configure_toolbar(self):
        self.tools.refresh_document()
    def load_table(self,data):
        self.csv_part.load(data);self.tools.csv_display.setCurrentIndex(0)

    def load_text(self, content, name):
        self.text_part.load(content, name, terms=self.terms)

    def csv_display_changed(self,index):
        if getattr(self.content,'_table_active',False):
            self.stack.setCurrentWidget(self.text if index else self.csv_table)
            self.mark_text();self.configure_toolbar()
    def set_preview_terms(self, terms):
        self.terms = terms
        self.local_search.setText(' '.join(terms))
        self.tools.present_matches(-1, 0)

    def reset_match_counter(self):
        self._pdf_metadata_timer.stop()
        self._pdf_metadata_rows = ()
        self.tools.present_matches(-1, 0)
        self.sync_nas_navigation()

    def document_query_changed(self, text):
        self.terms = [text] if text.strip() else []
        self.info.set_user_query(text)
        if self.stack.currentWidget() is self.pdf:
            self.pdf_part.search(text)
        elif self.stack.currentWidget() in (self.text, self.csv_table):
            self.mark_text()
        elif self.preview_state != 'loading':
            self.info.finish_without_document_match(bool(self.terms))

    def move_match(self, delta):
        widget = self.stack.currentWidget()
        if widget is self.pdf and self.search_model.count():
            self.pdf_part.move_match(delta)
        elif widget is self.csv_table and self.csv_part.matches:
            self.csv_part.move_match(delta)
        elif widget is self.text and self.text_part.text_matches:
            self.text_part.move_match(delta)
        elif self.info.snippet_total:
            self.info.move_nas(delta)
        elif widget is self.pdf:
            self.pdf_part.move_match(delta)

    def sync_nas_navigation(self):
        if self.tools.current_match < 0:
            previous, following = self.info.navigation() if self.info.snippet_source == 'nas' else (False, False)
            self.tools.set_match_navigation(previous, following)

    def present_pdf_matches(self, index, count):
        if self.stack.currentWidget() is self.pdf and self._pdf_active:
            self.tools.present_matches(index, count)
            if index >= 0:
                context = self.search_model.resultAtIndex(index).context
                self.info.show_document_match(index, count, context)
            else:
                self.sync_nas_navigation()

    def pdf_search_finished(self):
        if self._pdf_active and not self.search_model.count():
            self.info.finish_without_document_match(bool(self.terms))

    def present_text_matches(self, index, count):
        if self.stack.currentWidget() is self.text:
            self.tools.present_matches(index, count)
            if index >= 0:
                self.info.show_document_match(index, count, self.text_part.match_contexts[index])
            elif not getattr(self.text, 'page_mode', False):
                self.info.finish_without_document_match(bool(self.terms))

    def present_table_matches(self, index, count):
        if self.stack.currentWidget() is self.csv_table:
            self.tools.present_matches(index, count)
            if index >= 0:
                from .document_matches import MatchExcerpt, match_spans, search_patterns
                row, column = self.csv_part.matches[index]
                value = self.csv_part.model.value.rows[row][column]
                spans = tuple(match_spans(value, search_patterns(self.terms))) or ((0, len(value)),)
                self.info.show_document_match(index, count, MatchExcerpt(value, spans))
            elif not count:
                self.info.finish_without_document_match(bool(self.terms))

    def document_shown(self, kind):
        if kind in ('image', 'message'):
            self.info.finish_without_document_match(False)

    def check_unavailable_document(self, state):
        if state in ('notice', 'error') and self.stack.currentWidget() is self.message:
            self.info.finish_without_document_match(False)

    def mark_text(self):
        if self.stack.currentWidget() is self.csv_table:
            self.csv_part.search(self.terms)
        else:
            self.text_part.search(self.terms)

    def apply_zoom(self,*args):
        if self.stack.currentWidget() is self.image_view:self.image_view.set_zoom(self.zoom_percent.value()/100)
        else:self.pdf_part.apply_zoom()
    def manual_zoom(self,value):
        if self.stack.currentWidget() is self.image_view:self.image_view.set_zoom(value)
        else:self.pdf.setZoomFactor(value)
    def manual_zoom_percent(self,value):self.manual_zoom(value/100)
    def change_zoom(self,factor):
        if self.stack.currentWidget() is self.image_view:self.image_view.set_zoom(self.image_view.factor*factor)
        else:self.pdf.setZoomFactor(self.pdf.zoomFactor()*factor)
    def show_details(self, hit, path, keyword, *, companions=()):
        self.info.select_hit(hit, keyword)
        self.populate_metadata(hit, path, companions=companions)
        self.configure_toolbar()

    def populate_metadata(self, hit, path, *, companions=()):
        from ..storage_status import mapping_evidence

        owner = self.parent()
        names = getattr(getattr(owner, 'model', None), 'labels', {})
        resolver = getattr(getattr(owner, 'service', None), 'resolver', None)
        self.info.populate_metadata(hit, path, label_names=names, mapping_confirmed=mapping_evidence(resolver, hit),
                                    companions=companions)

    def schedule_pdf_metadata(self, rows):
        if rows:
            self._pdf_metadata_rows = rows
            self._pdf_metadata_timer.start()

    def apply_pdf_metadata(self):
        rows, self._pdf_metadata_rows = self._pdf_metadata_rows, ()
        self.info.update_pdf_metadata(rows)
    def update_availability(self,path):
        from ..storage_status import mapping_evidence
        resolver=getattr(getattr(self.parent(),'service',None),'resolver',None)
        self.info.update_availability(path,mapping_confirmed=mapping_evidence(resolver,self.info.storage_hit) if self.info.storage_hit else False)
    def closeEvent(self,event):
        self.clear_document();super().closeEvent(event)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self._preview_ready and not self._resize_timer.isActive():
            self._resize_timer.start(0)

    def apply_preview_resize(self):
        self.image_part.resize()
        self.set_layout(self.preview_layout)

    def set_online(self, online, *, eligible=True, reason="", busy=False, preparing=False, mapping_required=False):
        self.online = online
        self.online_notice.setVisible(not (self.stack.currentWidget() is self.message and (self.content.requires_download or reason and reason==self.message.text())))
        self.online_controls.setVisible(online or mapping_required)
        set_enabled(self.full_preview_button, online and eligible and not busy, PreviewTexts.tr("No further preview is confirmed for this result."))
        self.full_preview_button.setToolTip(reason)
        self.preview_mapping_button.setVisible(mapping_required)
        self.online_progress.setVisible(busy)
        self.full_cancel_button.setVisible(busy)
        self.online_notice.setText(
            PreviewTexts.tr("Checking file availability …") if preparing else
            PreviewTexts.tr("Preparing the file through Synology Drive …") if busy else
            reason or PreviewTexts.tr("Online file. Synology Drive must download the file for a full preview.")
        )


    def set_layout(self, position):
        tabbed=self.information_mode=='tabs' or self.information_mode=='auto' and self.width()<720
        orientation=Qt.Orientation.Vertical if self.width()<720 else Qt.Orientation.Horizontal
        details_visible = self.details_button.isChecked() and self.info.has_content()
        self.splitter.setOrientation(Qt.Orientation.Horizontal if tabbed else orientation)
        if orientation==Qt.Orientation.Vertical:
            self.details.setMinimumWidth(0);self.details.setMaximumWidth(16777215)
        was_tabbed=self.tabs.indexOf(self.preview_frame)>=0
        self.preview_layout=position
        if tabbed==was_tabbed:
            if not tabbed:self.clamp_details()
            return
        if tabbed:
            self._wide_sizes=self.splitter.sizes()
            self.splitter.hide()
            self.tabs.addTab(self.preview_frame,PreviewTexts.tr("Document"))
            self.tabs.addTab(self.details,PreviewTexts.tr("Information"))
            self.tabs.setTabVisible(1, details_visible)
            self.tabs.show()
        else:
            self.tabs.hide()
            for widget in (self.preview_frame,self.details):
                index=self.tabs.indexOf(widget)
                if index>=0:self.tabs.removeTab(index)
                self.splitter.addWidget(widget)
            self.preview_frame.show();self.stack.show()
            self.details.setVisible(details_visible)
            self.splitter.show()
            self.clamp_details()
            if orientation==Qt.Orientation.Horizontal:
                self.splitter.setSizes([max(0,self.width()-self.splitter.handleWidth()-self._details_width),self._details_width])
            else:self.splitter.setSizes([max(1,self.height()*2//3),max(1,self.height()//3)])

    def set_information_mode(self, mode, *, save=True):
        if mode not in ('beside','tabs','auto'):raise ValueError(mode)
        self.information_mode=mode
        if save:self.display_settings.setValue('preview_information',mode)
        self.set_layout(self.preview_layout)
        for value,action in self.tools.information_actions.items():action.setChecked(value==mode)
        if save:self.information_changed.emit(mode)

    @Slot(str)
    def apply_information_mode(self, mode):
        """Follow another preview without saving or echoing its change."""
        self.set_information_mode(mode,save=False)

    def toggle_details(self, visible):
        visible = visible and self.info.has_content()
        if self.tabs.indexOf(self.preview_frame)>=0:
            self.tabs.setTabVisible(1, visible)
        elif self.details.isHidden() == visible:
            self.details.setVisible(visible)
            if visible:QTimer.singleShot(0,self.clamp_details)


    def clamp_details(self):
        from shiboken6 import isValid
        if not isValid(self) or not getattr(self, '_preview_ready', False) or not isValid(self.details) or self.tabs.indexOf(self.preview_frame)>=0 or self.details.isHidden():return
        if self.splitter.orientation()==Qt.Orientation.Vertical:return
        extent=max(0,self.splitter.width()-self.splitter.handleWidth())
        self.details.setMinimumWidth(260)
        self.details.setMaximumWidth(max(260,round(extent*.45)))

    clear_document=forward("content","clear_document")
    set_state=forward("content","set_state")
    content_ready=forward("content","content_ready")
    show_message=forward("content","show_message")
    show_preview=forward("content","show_preview")
    has_local_text=forward("content","has_local_text")
    pdf_display_changed=forward("content","pdf_display_changed")
    refresh_pdf_text=forward("content","refresh_pdf_text")
    text_layer_changed=forward("content","text_layer_changed")
    focus_document_search=forward("tools","focus_document_search")
    escape_document_search=forward("tools","escape_document_search")
    ask_zoom=forward("tools","ask_zoom")
    ask_zoom_mode=forward("tools","ask_zoom_mode")
    ask_page=forward("tools","ask_page")
    ask_font_size=forward("tools","ask_font_size")
    sync_image_zoom=forward("tools","sync_image_zoom")
    update_match_counter=forward("tools","update_match_counter")
    sync_zoom_factor=forward("pdf_part","sync_zoom_factor")
    sync_zoom_mode=forward("pdf_part","sync_zoom_mode")
    restore_zoom=forward("pdf_part","restore_zoom")
    update_page_indicator=forward("pdf_part","update_page_indicator")
    jump=forward("pdf_part","jump")
    pdf_matches_changed=forward("pdf_part","pdf_matches_changed")
    pdf_status=forward("pdf_part","pdf_status")
    clear_details=forward("info","clear_details")
    show_fragment=forward("info","show_fragment")
    move_snippet=forward("info","move_snippet")
    disable_exact_highlights=forward("info","disable_exact_highlights")
    resize_image=forward("image_part","resize")
    terms=property(lambda self:getattr(self.content,"terms",None),lambda self,value:setattr(self.content,"terms",value))
    preview_state=property(lambda self:getattr(self.content,"preview_state",None),lambda self,value:setattr(self.content,"preview_state",value))
    _pdf_active=property(lambda self:getattr(self.content,"_pdf_active",None),lambda self,value:setattr(self.content,"_pdf_active",value))
    image_pixmap=property(lambda self:getattr(self.content,"image_pixmap",None),lambda self,value:setattr(self.content,"image_pixmap",value))
    base_notice=property(lambda self:getattr(self.content,"base_notice",None),lambda self,value:setattr(self.content,"base_notice",value))
    search_popup=property(lambda self:getattr(self.tools,"search_popup",None),lambda self,value:setattr(self.tools,"search_popup",value))
    popup_query=property(lambda self:getattr(self.tools,"popup_query",None),lambda self,value:setattr(self.tools,"popup_query",value))
    popup_counter=property(lambda self:getattr(self.tools,"popup_counter",None),lambda self,value:setattr(self.tools,"popup_counter",value))
    buffer=property(lambda self:getattr(self.pdf_part,"buffer",None),lambda self,value:setattr(self.pdf_part,"buffer",value))
    pending_match_delta=property(lambda self:getattr(self.pdf_part,"pending_match_delta",None),lambda self,value:setattr(self.pdf_part,"pending_match_delta",value))
    storage_hit=property(lambda self:getattr(self.info,"storage_hit",None),lambda self,value:setattr(self.info,"storage_hit",value))
    current_snippets=property(lambda self:getattr(self.info,"current_snippets",None),lambda self,value:setattr(self.info,"current_snippets",value))
    snippet_offset=property(lambda self:getattr(self.info,"snippet_offset",None),lambda self,value:setattr(self.info,"snippet_offset",value))
    snippet_total=property(lambda self:getattr(self.info,"snippet_total",None),lambda self,value:setattr(self.info,"snippet_total",value))
    text_matches=property(lambda self:getattr(self.text_part,"text_matches",None),lambda self,value:setattr(self.text_part,"text_matches",value))
    match_index=property(lambda self:(self.pdf_part if self.stack.currentWidget() is self.pdf else self.text_part).match_index)
