"""Shared spacing, typography, action hierarchy and native-palette colors."""

from PySide6.QtCore import QObject, Qt
import weakref
from .layout_items import application_layouts,take_widget
from PySide6.QtGui import QPalette, QColor

from .layout_store import legacy_layout
from .kit import tokens, Hint

SPACE = tokens.SPACE_M
MARGIN = tokens.SPACE_L
GROUP_SPACE = tokens.SPACE_L
INPUT_HEIGHT = tokens.HEIGHT_ROW
SEARCH_HEIGHT = tokens.HEIGHT_PANE_HEADER
ROW_HEIGHT = tokens.HEIGHT_ROW
LABEL_FALLBACK_COLOR=tokens.LIGHT.label_fallback

STATE_ROLE = int(Qt.ItemDataRole.UserRole)+181


def token_palette(widget):
    """Honor kit theme overrides even on legacy controllers named ``window``."""
    from PySide6.QtWidgets import QWidget
    node=widget
    while node is not None:
        mode=node.property(tokens.THEME_PROPERTY)
        if mode in ('light','dark'):return tokens.DARK if mode=='dark' else tokens.LIGHT
        node=node.parentWidget()
    return tokens.DARK if QWidget.window(widget).palette().color(QPalette.ColorRole.Window).lightness()<128 else tokens.LIGHT


def colors(widget):
    """Compatibility role names read exclusively from the kit palette."""
    palette = token_palette(widget)
    dark = palette is tokens.DARK
    result = {role: getattr(palette, role) for role in palette.roles()}
    result.update(pdf_background=palette.pdf_canvas,match=palette.find_match,active_match=palette.find_active,
                  selection_area=palette.find_selection,destructive=palette.danger,
                  match_background=palette.mark,match_text=palette.mark_text)
    return result


def color(widget, role):
    return QColor(colors(widget)[role])


def rich_text(label,text):
    """Qt QLabel ignores the palette's link role for its default HTML anchor."""
    import re
    label._theme_rich_source=text
    text=re.sub(r'<a\b',lambda match:'<a style="color:'+colors(label)['selection_line']+';"',text)
    label._theme_rich_rendered=text
    label.setText(text)


def role(widget, value):
    """Change a semantic role without a window-local stylesheet."""
    set_property(widget,'uiRole',value)


def state_label(label, state, text):
    role(label, state)
    if isinstance(label,KitStatusLine):label.set_state(state,text)
    else:label.setText(text)
    label.setAccessibleName(text)


# Steps of a running job by the key of its status or progress message.
_JOB_STEPS = {
    'download': ('download_progress',),
    'signature': ('checking_signature',),
    'install': ('installing', 'uninstalling', 'installing_models', 'removing_model', 'winget_installing',
                'installing_admin', 'uninstalling_confirmed', 'checking_installation'),
    'function': ('function_check', 'synthetic_function_check', 'checking_release'),
}
# Progress texts of providers that send translated text: German and English words.
_JOB_WORDS = {
    'download': ('download',),
    'signature': ('signature',),
    'install': ('install', 'setting up', 'removing'),
    'function': ('function check', 'checking the release'),
}
# Steps whose progress text the program details show in their own row.
_PROGRESS_KEYS = frozenset({'download_progress', 'checking_signature', 'installing_admin', 'function_check',
                            'synthetic_function_check', 'checking_release'})
# Fallback for a status without a state key; steps of earlier German releases carry a key.
_PROGRESS_WORDS = ('download', 'signature', 'function check', 'checking the release')


def _job_key(info):
    from ..tool_messages import SEPARATOR, is_message
    from ..tool_states import current_state

    return info.status.partition(SEPARATOR)[0] if is_message(info.status) else current_state(info)


def job_step(info):
    """The step of a running job: download, signature, install, function or check."""
    key = _job_key(info)
    status = info.status.casefold()
    for step in ('download', 'signature', 'install', 'function'):
        if key in _JOB_STEPS[step] or not key and any(word in status for word in _JOB_WORDS[step]):
            return step
    return 'check'


def job_progress(info):
    """Whether the status of a running job is a progress text of its own."""
    key = _job_key(info)
    if key:
        return key in _PROGRESS_KEYS
    return any(word in info.status.casefold() for word in _PROGRESS_WORDS)


def update_available(info):
    """Whether the program row shows "Update available" (not running, not failed)."""
    from ..tool_states import failed,has_status
    from ..external_tools import version
    if failed(info) or info.identifier=='abbyy' and has_status(info,'mismatch','unknown','ready','error') or info.installed is False:
        return False
    if info.available and info.version and version(info.available)>version(info.version):return True
    return bool(info.functional) and has_status(info,'update_available')


def component_state(info, *, active=False):
    """Presentation only; readiness still requires the backend's proof."""
    from ..tool_states import failed,has_status,status_text
    if failed(info):return 'error',ThemeTexts.tr("Error")
    if active:
        step=job_step(info)
        caption={'download':ThemeTexts.tr("Downloading"),'signature':ThemeTexts.tr("Signature"),
                 'install':ThemeTexts.tr("Installing"),'function':ThemeTexts.tr("Checking")}.get(step) or ThemeTexts.tr("Being checked")
        return 'checking',caption
    if info.identifier=='abbyy' and has_status(info,'mismatch'):return 'error',status_text(info)
    if info.identifier=='abbyy' and has_status(info,'unknown'):return 'warning',ThemeTexts.tr("Unknown")
    if info.identifier=='abbyy' and has_status(info,'ready','error'):return ('ready' if has_status(info,'ready') else 'error'),status_text(info)
    if info.installed is False:return 'error',ThemeTexts.tr("Missing")
    from ..external_tools import version
    if info.available and info.version and version(info.available)>version(info.version):return 'warning',ThemeTexts.tr("Update available")
    if info.functional or info.identifier=='abbyy' and has_status(info,'ready'):
        return ('warning',ThemeTexts.tr("Update available")) if has_status(info,'update_available') else ('ready',ThemeTexts.tr("Ready"))
    return 'neutral',ThemeTexts.tr("Not checked")


class ThemeTexts(QObject):
    pass


def language_state(model):
    if getattr(model,'error',''):
        # Older inventories marked an impossible check only by its German text.
        from ..config.legacy_names import LEGACY_STATUS
        if getattr(model,'unchecked',False) or model.error.startswith(LEGACY_STATUS['check_impossible']):
            return 'warning',ThemeTexts.tr("Check not possible")
        return 'error',ThemeTexts.tr("Error")
    if model.ready:return 'ready',ThemeTexts.tr("Ready")
    return ('neutral',ThemeTexts.tr("Not checked")) if model.installed else ('error',ThemeTexts.tr("Missing"))


def relative_font(widget, scale=1.0, *, bold=False):
    font=widget.font()
    if font.pointSizeF()>0:font.setPointSizeF(font.pointSizeF()*scale)
    elif font.pixelSize()>0:font.setPixelSize(round(font.pixelSize()*scale))
    font.setBold(bold)
    widget.setFont(font)


def matching_control_sizes(widgets,*,compact=False):
    """Use the largest native size hint and font metrics for one action row."""
    for widget in widgets:widget.ensurePolished()
    height=max(max(widget.sizeHint().height(),widget.fontMetrics().lineSpacing()+(SPACE//3 if compact else SPACE*2)) for widget in widgets)
    for widget in widgets:widget.setFixedHeight(height)


def fixed_font(widget):
    from PySide6.QtGui import QFontDatabase
    font=widget.font()
    font.setFamily(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family())
    return font


def glyph_font(widget,extent):
    font=widget.font();font.setPixelSize(round(extent*.78))
    return font


def set_spacing(layout, compact=False,compound=False):
    mode='zero' if compact else 'compound' if compound else 'normal'
    layout.setProperty('spacingMode',mode)
    layout.setSpacing(0 if compact else 4 if compound else SPACE)


def set_margins(layout, kind='content'):
    margins={'flat':(0,0,0,0),'content':(MARGIN,)*4,'dialog':(GROUP_SPACE,)*4,'section':(SPACE,)*4,
             'row':(SPACE//2,)*4,'chip':(SPACE//2,0,0,0),'indent':(SPACE*2,0,0,0),
             'top':(0,SPACE,0,0)}
    layout.setProperty('marginMode',kind);layout.setContentsMargins(*margins[kind])


def inherit_spacing(layout,reference):
    layout.setProperty('spacingMode','inherited');layout.setSpacing(reference.spacing())


def responsive_layouts(window):
    """Keep compound controls usable on small logical work areas/high DPI."""
    if not hasattr(window,'search_area') or window.centralWidget() is None:return
    compact=window.width()<window.fontMetrics().horizontalAdvance('M')*80
    regions=(window.centralWidget(),window.search_area,window.search_bar,window.results_container)
    for region in regions:
        if region.layout():set_spacing(region.layout(),compound=compact)
    if hasattr(window.search_bar,'button_column'):set_spacing(window.search_bar.button_column,compound=compact)
    set_margins(window.centralWidget().layout(),'flat' if compact else 'content')



def disabled_reason(widget):
    explicit=widget.property('disabledReason') if hasattr(widget,'property') else None
    if explicit:return str(explicit)
    text=widget.text() if callable(getattr(widget,'text',None)) else widget.accessibleName()
    text=text.replace('&','').casefold()
    tip=widget.toolTip() if callable(getattr(widget,'toolTip',None)) else ''
    # Captions and hints are compared in the interface language.
    hints=(ThemeTexts.tr("only for","disabled hint"),ThemeTexts.tr("missing","disabled hint"),
           ThemeTexts.tr("not available","disabled hint"),ThemeTexts.tr("first","disabled hint"),
           ThemeTexts.tr("not confirmed","disabled hint"),ThemeTexts.tr("running","disabled hint"),
           ThemeTexts.tr("no ","disabled hint"))
    if any(word.casefold() in tip.casefold() for word in hints):return tip
    def has(*words):return any(word.casefold() in text for word in words)
    if text in (ThemeTexts.tr("Search","button").casefold(),ThemeTexts.tr("Update search","button").casefold()):
        return ThemeTexts.tr("Enter a search term or a matching positive filter.")
    if 'pdf/a' in text:return ThemeTexts.tr("A function-checked Ghostscript is needed.")
    if 'ocr' in text and has(ThemeTexts.tr("process","button word"),ThemeTexts.tr("start","button word")):
        return ThemeTexts.tr("First mark locally available PDFs for OCR.")
    if has(ThemeTexts.tr("update","button word"),'update'):return ThemeTexts.tr("No confirmed update available, or a job is running.")
    if has(ThemeTexts.tr("cancel","button word")):return ThemeTexts.tr("No job that can be canceled is running.")
    if has(ThemeTexts.tr("stay signed in","button word"),ThemeTexts.tr("keep alive","button word")):
        return ThemeTexts.tr("Not proven yet. Measure it under Diagnosis and development.")
    return ThemeTexts.tr("First select a matching entry or end the running job.")


def set_enabled(widget,enabled,reason=None):
    """Disabled reasons belong to an action row, with an additional tooltip."""
    widget.setEnabled(bool(enabled))
    if reason is not None and hasattr(widget,'setProperty'):widget.setProperty('disabledReason',reason)
    if hasattr(widget,'setToolTip'):
        if not enabled:
            if not hasattr(widget,'_enabled_tooltip'):widget._enabled_tooltip=widget.toolTip()
            widget._disabled_tooltip=disabled_reason(widget)
            widget.setToolTip(widget._disabled_tooltip)
        elif hasattr(widget,'_enabled_tooltip'):
            if widget.toolTip()==getattr(widget,'_disabled_tooltip',None):widget.setToolTip(widget._enabled_tooltip)
            del widget._enabled_tooltip
    show_reason(widget)


def show_reason(widget):
    reason=getattr(widget,'_row_reason',None)
    if reason is not None:reason.refresh()



def adopt_number_fields(parent):
    from PySide6.QtWidgets import QAbstractSpinBox,QSpinBox,QDoubleSpinBox
    for spin in [*parent.findChildren(QSpinBox),*parent.findChildren(QDoubleSpinBox)]:
        spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        if not hasattr(spin,'_wheel_guard'):
            spin._wheel_guard=FocusWheel(spin);spin.installEventFilter(spin._wheel_guard)


def adopt_later_part(part):
    """Same rules as in ``apply_theme`` for a kit area that is built after its window."""
    from .kit.style import protect_layouts
    protect_layouts(part)
    adopt_number_fields(part)


def apply_layouts(window):
    from PySide6.QtWidgets import QLayout,QTableView,QTableWidget,QMainWindow,QStyledItemDelegate,QCalendarWidget
    content=window.centralWidget() if isinstance(window,QMainWindow) else window
    for layout in application_layouts(window):
        mode=layout.property('spacingMode')
        if mode!='inherited':layout.setSpacing(0 if mode=='zero' else 4 if mode=='compound' else SPACE)
        if layout.parent() is content and not layout.property('marginMode'):layout.setContentsMargins(MARGIN,MARGIN,MARGIN,MARGIN)
    adopt_number_fields(window)
    normalize_primary_buttons(window)
    for table in window.findChildren(QTableView):
        # Qt's calendar owns its internal date grid, not an application table.
        if isinstance(table.parentWidget(),QCalendarWidget):continue
        table.verticalHeader().hide()
        if not table.property('ownColumns'):interactive_table(table,fill=table.property('fillColumn'))
        else:table_header_actions(table,fill=table.property('fillColumn'))
        if isinstance(table,QTableWidget):
            table.horizontalHeader().setStretchLastSection(False)
            if table.rowCount()<500:table.resizeRowsToContents()
        if type(table.itemDelegate()) is QStyledItemDelegate and not hasattr(table,'_theme_delegate'):
            table._theme_delegate=ThemeItemDelegate(table);table.setItemDelegate(table._theme_delegate)


def selection_bar(painter,option,index):
    from PySide6.QtWidgets import QStyle
    if index.column()==0 and option.state & QStyle.StateFlag.State_Selected:
        painter.save();painter.fillRect(option.rect.left(),option.rect.top(),3,option.rect.height(),QColor(tokens.palette(option.widget).accent));painter.restore()


def fit_component_columns(table):
    """Measure styled headings and states; the program name fills free space."""
    from PySide6.QtWidgets import QHeaderView
    if hasattr(table,'_kit_columns'):table._kit_columns.schedule();return
    header=table.horizontalHeader()
    header.ensurePolished()
    header.setStretchLastSection(False)
    if hasattr(table,'_column_layout'):
        table._column_layout.schedule();return
    table.resizeColumnsToContents()
    for column in range(table.columnCount()):
        heading=table.horizontalHeaderItem(column)
        width=header.fontMetrics().horizontalAdvance(heading.text())+SPACE*2 if heading else 0
        for row in range(table.rowCount()):
            item=table.item(row,column)
            if item is not None:width=max(width,table.fontMetrics().horizontalAdvance(item.text())+SPACE*2)
        header.resizeSection(column,max(width,header.sectionSize(column)))
    interactive_table(table,fill=0)
    table.resizeRowsToContents()


def apply_application_style(app):
    """Use Fusion everywhere.

    The stylesheet below gives inputs borders and padding. Qt's native
    "windows11" style (default since Qt 6.7) cannot combine that with its own
    spin-box and combo-box sub-controls: arrows are painted over the text and
    drop-down frames lose their edges. Fusion renders stylesheet-styled inputs
    consistently on Windows and Linux and still follows the system palette.

    Set only once: ``setStyle`` goes through all widgets, and if Python deletes an earlier
    window meanwhile, Qt meets a deleted widget and crashes.
    """
    from PySide6.QtWidgets import QStyleFactory
    if app.style().name().casefold() != "fusion" and "Fusion" in QStyleFactory.keys():
        app.setStyle("Fusion")


def compact_number_input(spin, longest_text):
    """Spin box without arrow buttons, wide enough for its longest value.

    Used where adjacent buttons already step the value (PDF zoom and page).
    """
    from PySide6.QtWidgets import QAbstractSpinBox

    spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
    spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
    spin.setFixedWidth(spin.fontMetrics().horizontalAdvance(longest_text) + 24)


def apply_theme(window,*,colors_only=False):
    """A window with many widgets calls this with ``colors_only`` before it creates them.

    Setting the style sheet afterwards styles all of them again; the final call finds the same colors and leaves it."""
    window.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips, True)
    palette=QPalette(window.palette())
    palette.setColor(QPalette.ColorRole.Link,color(window,'selection_line'))
    palette.setColor(QPalette.ColorRole.LinkVisited,color(window,'selection_line'))
    window.setPalette(palette)
    from .kit.style import refresh_tree
    refresh_tree(window)  # components no longer watch palette changes one by one
    p=token_palette(window)
    background,card,border,text,muted=(getattr(p,role) for role in ('background','card','border','text','muted'))
    # Keep Qt's inherited native font. Converting a pixel font back to CSS
    # points applies a second DPI conversion on Windows (notably offscreen
    # and mixed-DPI screens) and can double every child's text metrics.
    colors=(background,card,border,text,muted,p.accent_line,p.on_accent)
    if getattr(window,'_theme_colors',None)!=colors or not window.styleSheet():
        window._theme_colors=colors
        window.setStyleSheet(
            f"""
    QMainWindow,QDialog {{ background:{background}; }}
    QMenuBar {{ background:{background}; color:{text}; padding:2px; border-bottom:1px solid {border}; }}
    QMenuBar::item {{ padding:4px 8px; background:transparent; }}
    QMenuBar::item:selected,QMenuBar::item:pressed {{ background:{card}; border-radius:3px; }}
    QMenu {{ background:{card}; color:{text}; border:1px solid {border}; menu-scrollable: 1; }}
    QMenu::item {{ padding:4px 12px; }}
    QMenu::item:disabled {{ color:{muted}; }}
    QMenu::separator {{ height:1px; background:{border}; margin:4px 8px; }}
    QMenu::item:selected {{ background:{p.accent_line}; color:{p.on_accent}; }}
    QSplitter::handle {{ background:{border}; }}
    QSplitter::handle:focus {{ background:{p.accent_line}; }}
    """
        )
    if colors_only:return
    from PySide6.QtWidgets import QLabel
    for label in window.findChildren(QLabel):
        text=label.text()
        if '<a ' in text and label.property('kit')!='link':
            raw=getattr(label,'_theme_rich_source',text) if text==getattr(label,'_theme_rich_rendered',None) else text
            rich_text(label,raw)
    apply_layouts(window)
    responsive_layouts(window)
    adopt_button_rows(window)


# Layout vocabulary. These classes own spacing, geometry and state styling.
from PySide6.QtCore import QObject,QEvent,QTimer,QSettings,Signal
from PySide6.QtWidgets import (QWidget,QFrame,QLabel,QPushButton,QToolButton,
    QVBoxLayout,QHBoxLayout,QFormLayout,QSizePolicy,QButtonGroup)
from .splitter import KeyboardSplitter


def set_property(widget,name,value):
    """Apply a dynamic style property, including an already assigned UI role."""
    widget.setProperty(name,value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


from PySide6.QtWidgets import QStyledItemDelegate


class ThemeItemDelegate(QStyledItemDelegate):
    """One stable Qt type, also while older windows are garbage-collected."""
    def initStyleOption(self,option,index):
        super().initStyleOption(option,index)
        table=self.parent()
        if hasattr(table,'indexWidget') and table.indexWidget(index) is not None:option.text='';return
        import re
        if option.rect.width()>0 and re.match(r'^(?:[A-Za-z]:[/\\]|/|\\\\)',option.text):
            from .path_display import middle_path
            option.text=middle_path(option.text,option.fontMetrics,max(30,option.rect.width()-12))
    def paint(self,painter,option,index):
        state=index.data(STATE_ROLE)
        if state:
            from PySide6.QtWidgets import QStyleOptionViewItem,QStyle
            styled=QStyleOptionViewItem(option);self.initStyleOption(styled,index)
            text=styled.text;styled.text=''
            widget=styled.widget or self.parent()
            widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem,styled,painter,widget)
            painter.save();painter.setPen(color(widget,state))
            painter.drawText(option.rect.adjusted(6,0,-4,0),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,text);painter.restore()
        else:super().paint(painter,option,index)
        selection_bar(painter,option,index)


from .kit import StatusLine as KitStatusLine,Section as KitSection,ButtonRow as KitButtonRow

class StatusDot(KitStatusLine):
    """Compatibility vocabulary; all drawing belongs to the kit StatusLine."""
    def __init__(self,state='neutral',text=None,parent=None):
        super().__init__(state,ThemeTexts.tr("Not checked") if text is None else text,parent=parent)
    def setText(self,text):self.set_state(self.property('uiRole') or 'neutral',text)
    def text(self):return self.word.text()+(' · '+self.detail.text() if self.detail.text() else '')
    def clear(self):self.setText('')
    def setWordWrap(self,value):self.word.setWordWrap(value);self.detail.setWordWrap(value)
    def setTextInteractionFlags(self,flags):self.word.setTextInteractionFlags(flags);self.detail.setTextInteractionFlags(flags)
    def setAlignment(self,value):self.word.setAlignment(value);self.detail.setAlignment(value)
    def setTextFormat(self,value):self.word.setTextFormat(value);self.detail.setTextFormat(value)


class StepCardHeader(QWidget):
    """Number, title and explanation shared by both external OCR routes."""
    def __init__(self,number,title,subtitle,parent=None):
        super().__init__(parent)
        row=QHBoxLayout(self);set_margins(row,'flat')
        class Number(QWidget):
            def paintEvent(badge,event):
                from PySide6.QtGui import QPainter
                with QPainter(badge) as painter:
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                    painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(color(badge,'selection_line'));painter.drawEllipse(badge.rect())
                    painter.setPen(QColor('white'));painter.drawText(badge.rect(),Qt.AlignmentFlag.AlignCenter,str(number))
        badge=Number(self);badge.setFixedSize(24,24);badge.setAccessibleName(ThemeTexts.tr('Step %1').replace('%1',str(number)));row.addWidget(badge,0,Qt.AlignmentFlag.AlignTop)
        labels=QVBoxLayout();labels.setSpacing(2);self.title=QLabel(title);relative_font(self.title,bold=True);labels.addWidget(self.title)
        self.subtitle=Hint(subtitle);labels.addWidget(self.subtitle);row.addLayout(labels,1)


from .kit import Link as LinkButton

class Reason(Hint):
    """The first disabled control's reason, once per explicit action row."""
    def __init__(self,controls=(),parent=None):
        super().__init__(parent=parent)
        self._controls=[]
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        for control in controls:self.register(control)
        self.refresh()

    @property
    def controls(self):return [control for reference in self._controls if (control:=reference()) is not None]

    def register(self,control):
        if control in self.controls:return
        self._controls.append(weakref.ref(control))
        control._row_reason=weakref.proxy(self)
        control.installEventFilter(self)
        changed=getattr(control,'changed',None)
        if changed is not None:changed.connect(self.refresh)

    def eventFilter(self,watched,event):
        if event.type() in (QEvent.Type.EnabledChange,QEvent.Type.Show,QEvent.Type.Hide,QEvent.Type.DynamicPropertyChange):
            QTimer.singleShot(0,self,self.refresh)
        return False

    def refresh(self):
        from shiboken6 import isValid
        text=next((disabled_reason(control) for control in self.controls
                   if isValid(control) and not control.isEnabled()
                   and not (isinstance(control,QWidget) and control.isHidden())), '')
        self.setText(text)
        if not text or self.parentWidget() is not None:
            self.setVisible(bool(text))

    def event(self,event):
        # Without a parent the text would open as its own window; it appears once it has one.
        if event.type()==QEvent.Type.ParentChange and self.parentWidget() is not None:
            self.setVisible(bool(self.text()))
        return super().event(event)


class ButtonRow(KitButtonRow):
    def __init__(self,primary=None,secondary=(),reason=True,parent=None):
        buttons=[*secondary,*([primary] if primary is not None else [])]
        for button in buttons:
            button.setProperty('primary',button is primary)
            if hasattr(button,'set_primary'):button.set_primary(button is primary)
        super().__init__(buttons,parent);self.primary=primary;self.content=self.row
        self.reason=Reason(buttons,self) if reason else None
        if self.reason is not None:self.row.insertWidget(0,self.reason,1)


class Section(KitSection):
    """Thin compatibility names around the binding kit section."""
    def __init__(self,title,actions=(),parent=None,*,collapsible=False,expanded=True,summary=''):
        super().__init__(title,parent,collapsible=collapsible,expanded=expanded,summary=summary,actions=actions)
        self.title=title;self.heading=self.title_label;self.heading_actions=self.actions
        self.toggle.clicked.disconnect();self.toggle.setCheckable(collapsible);self.toggle.setChecked(expanded)
        self.toggle.clicked.connect(lambda checked:self.set_expanded(checked))
    def set_title(self,title):self.title=title;super().set_title(title)
    def set_expanded(self,expanded):
        super().set_expanded(expanded)
        self.toggle.blockSignals(True);self.toggle.setChecked(expanded);self.toggle.blockSignals(False)


from .kit import SegmentedGroup as Segmented


from .kit import Splitter as KitSplitter

class Splitter(KitSplitter):
    def __init__(self,key,parent=None,*,orientation=Qt.Orientation.Horizontal,settings=None):
        super().__init__(orientation,parent,key=key,settings=settings);self.setProperty('ownState',True)
    def showEvent(self,event):
        if self.settings is None:
            owner=self.parentWidget()
            while owner is not None:
                settings=getattr(owner,'layout_settings',None) or getattr(owner,'settings',None)
                if isinstance(settings,QSettings):self.settings=settings;break
                owner=owner.parentWidget()
        saved=self._settings().value(self.key) if self.key else None
        from PySide6.QtCore import QByteArray
        if isinstance(saved,(bytes,QByteArray)):
            orientation=self.orientation();self.restoreState(saved);self.setOrientation(orientation);self._settings().setValue(self.key,self.sizes())
        super().showEvent(event)


def adopt_button_rows(window):
    """Bring legacy action rows under the same measured widths/reason policy."""
    from PySide6.QtWidgets import QLayout,QDialogButtonBox,QBoxLayout
    from .flow_layout import FlowLayout
    for layout in application_layouts(window):
        if getattr(layout,'_button_reason',None) is not None:continue
        if not isinstance(layout,(QBoxLayout,FlowLayout)):continue
        parent=layout.parentWidget()
        if isinstance(parent,(QDialogButtonBox,ButtonRow,Segmented)):continue
        buttons=[layout.itemAt(i).widget() for i in range(layout.count())
                 if isinstance(layout.itemAt(i).widget(),QPushButton)]
        if not buttons:continue
        # Input rows retain their growing field; actions keep their own hint.
        for button in buttons:
            button.setSizePolicy(QSizePolicy.Policy.Maximum,QSizePolicy.Policy.Fixed)
            layout.setAlignment(button,Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter) if isinstance(layout,QBoxLayout) else None
        if isinstance(layout,FlowLayout):
            reason=Reason(buttons,parent);layout.insertWidget(0,reason);layout._button_reason=reason
            continue
        if layout.direction() in (QBoxLayout.Direction.LeftToRight,QBoxLayout.Direction.RightToLeft):
            others=[layout.itemAt(i).widget() for i in range(layout.count())
                    if layout.itemAt(i).widget() is not None and layout.itemAt(i).widget() not in buttons]
            if others:continue
            reason=Reason(buttons,parent)
            layout.insertWidget(0,reason,1)
            layout._button_reason=reason
        else:
            # A lone full-width action becomes an explicit row in place.
            for button in buttons:
                index=layout.indexOf(button)
                if index<0:continue
                take_widget(layout,index)
                row=ButtonRow(primary=button if button.property('primary') else None,
                              secondary=() if button.property('primary') else (button,),parent=parent)
                layout.insertWidget(index,row)
            layout._button_reason=True


class FocusWheel(QObject):
    def eventFilter(self,widget,event):
        if event.type()==QEvent.Type.Wheel and not widget.hasFocus():
            event.ignore();return True
        return False


def normalize_primary_buttons(window):
    from PySide6.QtWidgets import QPushButton
    buttons=[b for b in window.findChildren(QPushButton) if b.window() is window and b.isVisibleTo(window)]
    for button in buttons:
        if button.property('workflowPrimary'):set_property(button,'primary',True)
    requested=[b for b in buttons if not b.property('workflowPrimary') and (b.property('primary') or b.objectName()=='searchButton')]
    priority=(ThemeTexts.tr("Save","button"),ThemeTexts.tr("Search","button"),
              ThemeTexts.tr("Process marked PDFs with OCR …","button"),ThemeTexts.tr("Apply …","button"))
    enabled=[b for b in requested if b.isEnabled()]
    chosen=next((b for title in priority for b in enabled if b.text()==title),enabled[-1] if enabled else None)
    for button in requested:
        set_property(button,'primary',button is chosen)


def table_header_actions(table,*,fill):
    from PySide6.QtWidgets import QMenu,QHeaderView
    if fill is None:raise ValueError('Each application table must declare fillColumn explicitly')
    table.setProperty('fillColumn',fill)
    if hasattr(table,'_header_actions'):return
    header=table.horizontalHeader();header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    header.sectionHandleDoubleClicked.connect(table.resizeColumnToContents)
    table._header_actions=True
    table._default_column_widths=[header.sectionSize(c) for c in range(header.count())]
    def reset():
        for c,width in enumerate(table._default_column_widths):header.resizeSection(c,width)
        if hasattr(table,'_column_layout'):table._column_layout.schedule()
    table.reset_column_widths=reset
    if table.property('ownHeaderMenu') or header.contextMenuPolicy()==Qt.ContextMenuPolicy.CustomContextMenu:return
    header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    def menu(position):
        popup=QMenu(table);popup.addAction(ThemeTexts.tr('Reset column widths'),reset);popup.exec(header.mapToGlobal(position))
    header.customContextMenuRequested.connect(menu)


def interactive_table(table,*,fill,key=None,settings=None):
    """One flexible column, every section resizable; persist user widths."""
    from PySide6.QtWidgets import QHeaderView
    if hasattr(table,'_kit_columns'):table._kit_columns.fill=fill;table._kit_columns.schedule();return
    table_header_actions(table,fill=fill)
    header=table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    header.setSectionsMovable(True)
    if hasattr(table,'_column_layout'):
        if fill is not None:table._column_layout.fill=fill
        table._column_layout.schedule();return
    table._column_layout=InteractiveColumns(table,fill,key,settings)


class InteractiveColumns(QObject):
    def __init__(self,table,fill,key,settings):
        super().__init__(table)
        import hashlib
        self.table=table;self.fill=fill;self.busy=False;self.pending=False;self.restored=False
        parent=table.parentWidget();names=[]
        while parent is not None:
            names.append(type(parent).__name__)
            if settings is None:settings=getattr(parent,'layout_settings',None)
            parent=parent.parentWidget()
        headings=[str(table.model().headerData(c,Qt.Orientation.Horizontal)) for c in range(table.model().columnCount())] if table.model() else []
        identity='/'.join(names)+table.objectName()+'|'.join(headings)
        self.key='tables/'+(key or hashlib.sha256(identity.encode()).hexdigest()[:20])
        self.settings=settings or legacy_layout()
        table.installEventFilter(self)
        table.horizontalHeader().sectionResized.connect(self.changed)
        table.horizontalHeader().sectionMoved.connect(self.save)
        self.schedule()
    def eventFilter(self,watched,event):
        if event.type() in (QEvent.Type.Resize,QEvent.Type.Show):self.schedule()
        return False
    def schedule(self):
        if not self.pending:self.pending=True;QTimer.singleShot(0,self,self.fit)
    def changed(self,*args):
        if not self.busy:self.save()
    def save(self,*args):
        if self.restored and not self.busy:
            self.settings.setValue(self.key,self.table.horizontalHeader().saveState())
    def fit(self):
        self.pending=False;header=self.table.horizontalHeader()
        self.busy=True
        if not self.restored:
            self.restored=True;saved=self.settings.value(self.key)
            if saved:header.restoreState(saved)
        from PySide6.QtWidgets import QHeaderView
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive);header.setStretchLastSection(False)
        count=header.count()
        if count and self.fill<count and not header.isSectionHidden(self.fill):
            other=sum(header.sectionSize(c) for c in range(count) if c!=self.fill and not header.isSectionHidden(c))
            header.resizeSection(self.fill,max(header.minimumSectionSize(),self.table.width()-self.table.frameWidth()*2-(self.table.verticalScrollBar().width() if self.table.verticalScrollBar().isVisible() else 0)-other))
        self.busy=False
