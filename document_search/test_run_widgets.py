"""Measure the actual widgets, including known short-lived top-level windows."""
from .ui.kit import Choice
from .ui.latency import test_run_work
import os
import platform
from weakref import WeakSet, ref
from PySide6.QtCore import QObject, QEvent, QPoint, QTimer, Qt, Slot
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid


def rect_data(rect):
    return dict(x=rect.x(),y=rect.y(),width=rect.width(),height=rect.height())


def environment(window):
    from .runtime_identity import runtime_identity
    runtime=runtime_identity()
    runtime=dict({key:value for key,value in runtime.items() if key not in ('origin','local_changes')},
                 origin=runtime['origin'],local_changes=runtime['local_changes'])
    return dict(runtime=runtime,windows_version=platform.win32_ver() if os.name=='nt' else None,
                operating_system=platform.system(),
                screens=[dict(geometry=rect_data(s.geometry()),scaling=s.devicePixelRatio(),
                                  dpi=s.logicalDotsPerInch()) for s in QApplication.screens()],
                font_size=window.font().pointSizeF(),
                settings={key:window.config.to_settings().get(key) for key in (
                    'result_view','doubleclick_action','open_download_confirm_mb','preview_default','default_zoom','include_drive_shared',
                    'load_step','result_memory_mb','page_size','info_visible')},
                recycle_bin_hide=window.filters.values().exclude_recycle)


def window_data(widget):
    owner=widget.parentWidget()
    result=dict(title=widget.windowTitle(),modal=widget.isModal(),
                geometry=rect_data(widget.geometry()),visible=widget.isVisible(),
                owner=owner.windowTitle() if owner else None, windows_style=None,
                owner_present=owner is not None, own_taskbar_entry=None)
    if os.name=='nt' and QApplication.platformName()=='windows' and widget.windowHandle():
        import ctypes
        from ctypes import wintypes
        user=ctypes.WinDLL('user32',use_last_error=True)
        getter=user.GetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p)==8 else user.GetWindowLongW
        getter.argtypes=(wintypes.HWND,ctypes.c_int)
        getter.restype=ctypes.c_ssize_t
        handle=int(widget.winId())
        style=getter(handle,-20)
        native_owner=getter(handle,-8)
        result.update(windows_style=hex(style),owner_present=bool(native_owner),
                      own_taskbar_entry=bool(style&0x40000) or not bool(native_owner or style&0x80))
    return result


class WindowObserver(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.app = QApplication.instance()
        self.events = []
        self.watched = WeakSet()
        self.stopped = False
        for widget in self.app.topLevelWidgets():
            self.watch(widget)
        self.app.focusWindowChanged.connect(self.discover)
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.discover)
        self.timer.start()

    def watch(self, widget):
        self.watched.add(widget)
        widget.installEventFilter(self)

    @Slot()
    def discover(self):
        for widget in self.app.topLevelWidgets():
            if widget not in self.watched:
                self.watch(widget)
                if widget.isVisible():
                    self.record(widget)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Show and watched.isWindow():
            self.record(watched)
        return False

    def record(self, widget):
        record = window_data(widget)
        self.events.append(record)
        widget_ref = ref(widget)

        def refresh():
            # WorkspaceDialog applies native owner and style inside showEvent.
            window = widget_ref()
            if window is not None and isValid(window) and window.isVisible():
                record.update(window_data(window))

        QTimer.singleShot(0, self, refresh)

    def snapshot(self):
        if not self.stopped:
            self.discover()
        return dict(window=[window_data(w) for w in self.app.topLevelWidgets() if w.isVisible()],
                    appeared_windows=list(self.events))

    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        self.timer.stop()
        self.app.focusWindowChanged.disconnect(self.discover)
        for widget in self.watched:
            if isValid(widget):
                widget.removeEventFilter(self)
        self.watched.clear()


def menu_data(menu):
    return [dict(text=a.text(),active=a.isEnabled(),bold=a.font().bold(),tooltip=a.toolTip(),
                 divider=a.isSeparator(),submenu=menu_data(a.menu()) if a.menu() else [])
            for a in menu.actions()]


@test_run_work()
def editor_data(dialog):

    from .ui.special_condition import SpecialConditionRow
    def plain(widget):
        editor=getattr(widget,'editor',widget)
        return editor.currentText() if isinstance(editor,Choice) else editor.text() if hasattr(editor,'text') else ''
    rows=[]
    for row in dialog.rows() if hasattr(dialog,'rows') else dialog.findChildren(SpecialConditionRow):
        controls=[(key,getattr(row,key,None)) for key in ('field','operator','value','end')]
        rects={key:widget.rect().translated(widget.mapTo(dialog,QPoint(0,0)))
               for key,widget in controls if isinstance(widget,QWidget) and widget.isVisible()}
        value=getattr(row,'value',None)
        editor=getattr(value,'editor',value)
        rows.append(dict(field=row.field.currentText(),field_name=row.field.currentData(),
                         comparison=row.operator.currentText(),value=plain(value),value_until=plain(getattr(row,'end',None)),
                         value_field=type(editor).__name__,notices=[row.field.toolTip(),row.operator.toolTip()],
                         groupable=getattr(row,'groupable',True),
                         rectangles={k:rect_data(v) for k,v in rects.items()},
                         overlap=[(a,b) for i,(a,r) in enumerate(rects.items())
                                       for b,s in list(rects.items())[i+1:] if r.intersects(s)],
                         clipped=[k for k,r in rects.items() if not dialog.rect().contains(r)]))
    if not rows and not hasattr(dialog,'rows'):
        rows=[dict(field=dialog.windowTitle(),comparison='',value_field=type(dialog).__name__)]
    interaction=getattr(dialog,'interaction',None)
    return dict(rows=rows,plain_text=interaction.summary.full_text if interaction else '',
                geometry=rect_data(dialog.geometry()))


@test_run_work()
def control_data(root):
    """Visible controls, excluding Qt's private editors and popup/scroll chrome."""
    from PySide6.QtWidgets import (QAbstractButton,QAbstractSpinBox,QAbstractItemView,
        QComboBox,QLineEdit,QProgressBar,QTabWidget,QTextEdit,QPlainTextEdit,QScrollArea,QGroupBox,
        QTabBar,QHeaderView,QLabel)
    types=(QAbstractButton,QAbstractSpinBox,QAbstractItemView,QComboBox,QLineEdit,
        QProgressBar,QTabWidget,QTextEdit,QPlainTextEdit,QScrollArea,QGroupBox,QLabel)
    entries=[];widgets=[]
    for widget in [root,*root.findChildren(QWidget)]:
        if isinstance(widget,QHeaderView) or widget.inherits('QTableCornerButton'):continue
        if not (isinstance(widget,types) or widget.property('kit') in ('segmented','split-button','radio-group')) or not widget.isVisibleTo(root) or widget.isWindow() and widget is not root:continue
        if not widget.property('kit'):
            parent=widget.parentWidget();embedded=False
            while parent is not None and parent is not root:
                if isinstance(parent,(QAbstractSpinBox,QComboBox,QLineEdit,QTabBar,QHeaderView,QLabel)) or parent.property('kit') in ('segmented','split-button'):
                    embedded=True;break
                parent=parent.parentWidget()
            if embedded:continue
        rectangle=widget.rect().translated(widget.mapTo(root,QPoint()))
        visible=rectangle.intersected(root.rect())
        parent=widget.parentWidget()
        while parent is not None and parent is not root:
            visible=visible.intersected(parent.rect().translated(parent.mapTo(root,QPoint())))
            parent=parent.parentWidget()
        if visible.isEmpty():continue
        text=getattr(widget,'text',lambda:'')()
        if isinstance(widget,QLineEdit) and widget.echoMode()!=QLineEdit.EchoMode.Normal:text='gesetzt ja' if text else 'set no'
        entries.append(dict(class_name=type(widget).__name__,name=widget.objectName(),text=text if isinstance(text,str) else '',
            component=bool(widget.property('kit')) or isinstance(widget,QLabel),kit=widget.property('kit'),rectangle=rect_data(rectangle),
            clipped=visible!=rectangle,overlap=[]))
        if isinstance(widget,QLabel):
            from PySide6.QtCore import Qt
            text_rect = widget.fontMetrics().boundingRect(widget.contentsRect(), int(widget.alignment()) | (int(Qt.TextFlag.TextWordWrap) if widget.wordWrap() else 0), widget.text())
            rectangle = text_rect.translated(widget.mapTo(root,QPoint()))
        widgets.append((widget,rectangle))
    for i,(widget,rectangle) in enumerate(widgets):
        for j,(other,other_rect) in enumerate(widgets[i+1:],i+1):
            if widget.isAncestorOf(other) or other.isAncestorOf(widget):continue
            if rectangle.intersects(other_rect):
                entries[i]['overlap'].append(j);entries[j]['overlap'].append(i)
    return dict(controls=entries,foreign_controls=sum(not entry['component'] for entry in entries))
