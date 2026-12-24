"""Result workspace construction; parent is used only for Qt ownership/events."""
from ..theme import Splitter
from ..kit import PaneHeader,EmptyState,Banner,Button,ScrollPane
from dataclasses import dataclass
from typing import Any
from PySide6.QtCore import Qt, QObject
from PySide6.QtWidgets import QScrollArea,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QSizePolicy,QStackedWidget
from ..result_filter_panel import ResultFilterPanel
from ..preview_pane import PreviewPane
from ..splitter import KeyboardSplitter
from ..theme import set_margins,ButtonRow



class WorkspaceViewTexts(QObject):
    pass


def aborted_title():
    return WorkspaceViewTexts.tr("Search canceled")

def aborted_text():
    return WorkspaceViewTexts.tr("The search was canceled before the first results arrived. Press Enter or choose “Search” to try again.")



class ConnectionNotice(QWidget):
    """Offline banner and one shared, exclusive results/empty page stack."""
    def __init__(self,label,button,table,heading,start_panel,filter_scope,spelling):
        super().__init__();self.blocked=False;self.summary=None;self.button=button;self.result_widget=table
        self.table=table;self.heading=heading;self.start_panel=start_panel;self.filter_scope=filter_scope;self.spelling=spelling
        self.initial=True;self.loading=False;self.aborted=False;self.empty_message='';self.offline_text='';self.offline_action=True
        self.has_rows=lambda:bool(getattr(table.model().sourceModel(),'rows',()))
        self.visible_rows=lambda:bool(table.model().visible_hits) if hasattr(table.model(),'visible_hits') else bool(table.model().rowCount())
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        self.banner=Banner(kind="warning", text="", action=button);layout.addWidget(self.banner);self.hide()
        self.body_stack=QStackedWidget();self.body_stack.addWidget(table)
        self.empty=EmptyState(WorkspaceViewTexts.tr("No results"));self.empty_scroll=self.scroll_page(self.empty);self.body_stack.addWidget(self.empty_scroll)
        self.start_scroll=self.scroll_page(start_panel);self.body_stack.addWidget(self.start_scroll)
        self.body_stack.setMinimumHeight(54)
        self.label=self.empty.text;label.deleteLater()
        for signal in (table.model().modelReset,table.model().rowsInserted,table.model().rowsRemoved,table.model().layoutChanged):signal.connect(self.refresh)
        source=table.model().sourceModel()
        if source is not None:
            # Teil L9: Die Seite folgt auch dem Quellmodell, damit die Ladeseite
            # nach dem ersten Paket sicher der Liste oder Karte weicht.
            for signal in (source.modelReset,source.rowsInserted,source.rowsRemoved):signal.connect(self.refresh)
        self.refresh()

    @staticmethod
    def scroll_page(widget):
        return ScrollPane(widget, surface='window')

    def bind_summary(self,summary):self.summary=summary

    def set_result_widget(self,widget):
        self.result_widget=widget
        if self.body_stack.indexOf(widget)<0:self.body_stack.addWidget(widget)
        self.refresh()

    def present(self,text='',*,initial=False,loading=False,aborted=False):
        self.empty_message=text;self.initial=initial;self.loading=loading;self.aborted=aborted;self.refresh()

    def keeps_result_widget(self):
        """Teil P8: die Kartenansicht bleibt bei null Treffern sichtbar (Hinweis in Liste und Karte)."""
        current=getattr(self.result_widget,'currentWidget',lambda:None)()
        return bool(getattr(current,'keeps_empty_results',False))

    def select_page(self,widget):
        if self.body_stack.currentWidget() is not widget:self.body_stack.setCurrentWidget(widget)

    def refresh(self,*args):
        rows=self.has_rows();banner=self.blocked and rows
        self.setVisible(banner);self.banner.setVisible(banner)
        if self.blocked:
            if rows:
                self.banner.layout().addWidget(self.button);self.button.setVisible(self.offline_action)
                self.banner.set_text(kind="warning", text=WorkspaceViewTexts.tr("Connection interrupted; displayed results remain available. %1").replace("%1", self.offline_text))
                if self.visible_rows():self.select_page(self.result_widget)
                else:
                    self.empty.set_text(WorkspaceViewTexts.tr("No results match the result filters"),self.empty_message or WorkspaceViewTexts.tr("Reset the result filters."))
                    self.select_page(self.empty_scroll)
            else:
                self.empty.set_text(WorkspaceViewTexts.tr("Connection interrupted"),self.offline_text)
                self.empty.layout().insertWidget(4,self.button,0,Qt.AlignmentFlag.AlignHCenter);self.button.setVisible(self.offline_action)
                self.select_page(self.empty_scroll)
            return
        self.button.hide()
        if rows and (self.visible_rows() or self.keeps_result_widget()):
            self.select_page(self.result_widget)
        elif self.initial and not rows:
            self.start_panel.show();self.select_page(self.start_scroll)
        else:
            # Auftrag 44 K1: abgebrochen vor der ersten Seite ist kein Ergebnis; kein „Keine Treffer“.
            # Eine noch wartende Zählung (keep_waiting_count) gilt dabei nicht als laufende Suche.
            if rows:title=WorkspaceViewTexts.tr("No results match the result filters")
            elif self.aborted:title=aborted_title()
            elif self.loading:title=WorkspaceViewTexts.tr("Searching")
            else:title=WorkspaceViewTexts.tr("No results")
            default=(WorkspaceViewTexts.tr("Loading results …") if self.loading and not self.aborted
                     else aborted_text() if self.aborted and not rows else WorkspaceViewTexts.tr("No documents found. Change the search text or broaden the filters."))
            self.empty.set_text(title,self.empty_message or default)
            self.select_page(self.empty_scroll)

    def show_message(self,text,*,action=True):
        self.blocked=True;self.offline_text=text;self.offline_action=action
        if not self.has_rows():
            for widget in (self.heading,self.filter_scope,self.spelling):widget.hide()
            if self.summary is not None:self.summary.presentation=None;self.summary.setText(text)
        self.refresh()

    def restore(self):
        self.blocked=False;self.heading.show();self.refresh()


@dataclass
class WorkspaceWidgets:
    filter_scope_notice: Any = None
    spelling_notice: Any = None
    connection_notice: Any = None
    reconnect_button: Any = None
    results_layout: Any = None
    table_head: Any = None
    start_panel: Any = None
    example_buttons: Any = None
    empty_notice: Any = None
    filter_button: Any = None
    filter_scroll: Any = None
    filters: Any = None
    preview: Any = None
    results_container: Any = None
    results_heading: Any = None
    right_splitter: Any = None
    splitter: Any = None


def discard_narrow_filter_state(settings):
    from PySide6.QtCore import QByteArray,QDataStream
    key='splitters/workspace_view/workspace_widgets/view.splitter'
    saved=settings.value(key)
    invalid=False
    if isinstance(saved,(list,tuple)) and saved:
        try:invalid=int(saved[0])<220
        except (ValueError,TypeError):invalid=True
    legacy=settings.value('horizontal')
    if isinstance(legacy,(bytes,QByteArray)) and len(legacy)>=16:
        stream=QDataStream(QByteArray(legacy))
        if stream.readInt32()==255 and stream.readInt32()==1 and stream.readUInt32()==2:
            invalid=invalid or stream.readInt32()<220
    if invalid:
        settings.remove(key);settings.remove('horizontal')
    return invalid


def workspace_widgets(parent,config,wide_screen,detach_preview,fill_example,layout_settings,preview_button,preview_position,preview_position_combo,saved_store,set_preview_position,table):
    """The containers are created first, each inside its own container, and are filled afterwards.

    Moving a finished area into another container makes Qt style and measure all widgets in it again."""
    view=WorkspaceWidgets()
    view.filter_button = Button(WorkspaceViewTexts.tr("Result filters"))
    view.filter_button.setCheckable(True)
    view.filter_button.setChecked(True)
    view.filter_button.setText(WorkspaceViewTexts.tr("Result filters"))
    view.filter_button.setToolTip(WorkspaceViewTexts.tr("Toggle the left sidebar: narrow loaded results without a new NAS search"))
    view.filter_button.setAccessibleName(WorkspaceViewTexts.tr("Toggle result filters"))
    # hidden-adapter: Qt-Zustandsadapter für Ansichtsmenü und Tastenkürzel; kein zweiter sichtbarer Filterknopf.
    view.filter_button.setParent(parent)
    view.filter_button.hide()
    discarded=discard_narrow_filter_state(layout_settings)
    view.splitter = Splitter(key='workspace_view/workspace_widgets/view.splitter', parent=parent.centralWidget(), orientation=Qt.Orientation.Horizontal)
    view.splitter.setChildrenCollapsible(False);view.splitter.setProperty("discardedNarrowFilter",discarded)
    filter_pane=QWidget();filter_pane.setMinimumWidth(220);filter_pane.setMaximumWidth(470)
    view.splitter.addWidget(filter_pane)
    view.filter_scroll = ScrollPane(parent=filter_pane)
    view.filters = ResultFilterPanel(saved_store, view.filter_scroll.viewport(), layout_settings=layout_settings, stepwise=True)
    view.filter_scroll.setProperty("sidebarRegion", WorkspaceViewTexts.tr("Scroll area"))
    view.filters.setProperty("sidebarRegion", WorkspaceViewTexts.tr("Result filters"))
    view.filters.related_panel.setProperty("sidebarRegion", WorkspaceViewTexts.tr("Related terms"))
    view.filter_scroll.setWidgetResizable(True)
    view.filter_scroll.setWidget(view.filters)
    view.filter_scroll.setMinimumWidth(220)
    view.filter_scroll.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Ignored)
    view.filter_scroll.setVisible(view.filter_button.isChecked())
    view.filter_button.toggled.connect(view.filter_scroll.setVisible)
    view.filter_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    view.filter_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    filter_layout=QVBoxLayout(filter_pane);filter_layout.setContentsMargins(0,0,0,0);filter_layout.setSpacing(0);filter_layout.addWidget(view.filters.pane_header);filter_layout.addWidget(view.filter_scroll,1)
    view.filter_button.toggled.connect(filter_pane.setVisible)
    QWidget.setTabOrder(view.filter_button,view.filters.reset_button)
    view.right_splitter = Splitter(key='layout_'+preview_position, orientation=Qt.Orientation.Horizontal if preview_position == 'right' else Qt.Orientation.Vertical)
    view.right_splitter.setChildrenCollapsible(False)
    view.splitter.addWidget(view.right_splitter)
    view.results_container = QWidget()
    view.right_splitter.addWidget(view.results_container)
    results_layout = QVBoxLayout(view.results_container)
    set_margins(results_layout, 'flat')
    from ..flow_layout import FlowLayout
    table_head = QHBoxLayout()
    set_margins(table_head, 'flat')
    from ..header_labels import elide_header
    result_header=elide_header(PaneHeader(WorkspaceViewTexts.tr("Search results")));results_layout.addWidget(result_header)
    result_header.setProperty("resultHeading", True)
    table_head=result_header.actions
    results_layout.addWidget(view.filters.active_bar)
    from ..results_status import CountHeading
    view.results_heading=result_header.title;view.results_heading.pane_header=result_header
    view.results_heading.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);view.results_heading.setMinimumWidth(16);view.results_heading.setMaximumWidth(view.results_heading.sizeHint().width());result_header.layout().setStretchFactor(view.results_heading,1)
    from .view import start_panel
    view.start_panel, view.example_buttons = start_panel(table, fill_example)
    view.start_panel.setAutoFillBackground(True)
    table.viewport().installEventFilter(parent)
    view.filter_scope_notice = QLabel()
    view.filter_scope_notice.setWordWrap(True)
    scope_policy = view.filter_scope_notice.sizePolicy()
    scope_policy.setRetainSizeWhenHidden(True)
    view.filter_scope_notice.setSizePolicy(scope_policy)
    view.filter_scope_notice.hide()
    results_layout.addWidget(view.filter_scope_notice)
    # Abnahme S-d, Punkt 10 (Entwurf 0452f C, Legende 7): nur über eine Schreibweise gefunden.
    from ..kit import Hint
    parent.name_spelling_hint = Hint('')
    parent.name_spelling_hint.hide()
    results_layout.addWidget(parent.name_spelling_hint)
    view.spelling_notice = parent.search_bar.spelling_notice
    view.empty_notice = QLabel()
    view.empty_notice.hide()
    view.empty_notice.setWordWrap(True)
    view.reconnect_button=Button(WorkspaceViewTexts.tr("Reconnect"))
    view.reconnect_button.hide()
    view.connection_notice=ConnectionNotice(view.empty_notice,view.reconnect_button,table,
        view.results_heading,view.start_panel,view.filter_scope_notice,view.spelling_notice)
    view.empty_notice=view.connection_notice.label
    results_layout.addWidget(view.connection_notice)
    # Teil S-b: „Meinten Sie“ nur im leeren Bereich (Entwurf 0452g G).
    from ..meant_notice import MeantNotice
    parent.meant_notice=MeantNotice(view.connection_notice.empty)
    results_layout.addWidget(view.connection_notice.body_stack,1)
    view.preview = PreviewPane(view.right_splitter, owner=parent)
    view.preview.set_layout(preview_position)
    view.preview.setVisible(preview_button.isChecked())
    view.right_splitter.addWidget(view.preview)
    view.right_splitter.setStretchFactor(0,1);view.right_splitter.setStretchFactor(1,0)
    view.right_splitter.set_default_sizes([max(200,parent.width()-260-640-12),640] if preview_position == 'right' else [540,300])
    zoom = config.default_zoom if config.default_zoom != 'auto' else 'page' if preview_position == 'right' else 'width'
    view.preview.restore_zoom(layout_settings.value('zoom_' + preview_position, zoom), layout_settings.value('zoom_percent_' + preview_position, layout_settings.value('zoom_percent', 100, type=int), type=int))
    view.preview.details_button.setChecked(layout_settings.value('details_visible',config.info_visible,type=bool))
    view.preview.details_button.toggled.connect(lambda checked:layout_settings.setValue('details_visible',checked))
    view.preview.detach_requested.connect(detach_preview)
    preview_position_combo.currentIndexChanged.connect(lambda: set_preview_position(preview_position_combo.currentData()))
    view.splitter.setStretchFactor(0, 0)
    view.splitter.setStretchFactor(1, 1)
    view.splitter.set_default_sizes([240, max(300, parent.width() - 246)])
    from ..splitter_migration import migrate_splitter
    from types import SimpleNamespace
    for position in ('right','bottom'):migrate_splitter(layout_settings,'layout_'+position,SimpleNamespace(key='splitters/layout_'+position))
    for key, splitter in (('horizontal', view.splitter), ('preview_details', view.preview.splitter)):
        splitter.settings=layout_settings
        migrate_splitter(layout_settings,key,splitter)
    view.filters.installEventFilter(parent);view.splitter.installEventFilter(parent)
    view.results_layout=results_layout
    view.table_head=table_head
    return view
