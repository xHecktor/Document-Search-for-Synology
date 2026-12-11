"""Reusable, screen-bounded normal geometry for all larger workspaces."""
from PySide6.QtCore import QObject,QEvent,QTimer,Qt
from .theme import apply_theme,apply_layouts


class WindowState(QObject):
    def __init__(self,window,key,settings):
        super().__init__(window)
        self.window,self.key,self.settings=window,'windows/'+key,settings
        self.restored=False
        # Apply the window palette before descendants exist. Reapplying its
        # stylesheet on Show repolishes every already styled kit control.
        apply_theme(window)
        window.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint,True)
        window.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint,True)
        window.installEventFilter(self)

    def eventFilter(self,watched,event):
        if event.type()==QEvent.Type.WindowActivate:
            owner=self.window
            while owner is not None and not hasattr(owner,'tool_updates'):owner=owner.parentWidget()
            if owner is not None and getattr(owner.tool_updates,'manual_pending',None):
                QTimer.singleShot(0,owner,owner.tool_updates.recheck_manual)
        if event.type()==QEvent.Type.Show and not self.restored:
            self.restored=True
            if self.settings is not None:
                geometry=self.settings.value(self.key+'/geometry')
                if geometry:
                    self.window.restoreGeometry(geometry)
                    from .window_geometry import repair_restored_geometry
                    repair_restored_geometry(self.window,self.window.size())
                QTimer.singleShot(0,self.window,self.restore_splits)
            if self.window.property('synchronousLayouts'):apply_layouts(self.window)
            else:QTimer.singleShot(0,self.window,lambda:apply_layouts(self.window))
            from .splitter_metrics import watch_splitters
            QTimer.singleShot(0,self.window,lambda:watch_splitters(self.window))
        if event.type() in (QEvent.Type.Hide,QEvent.Type.Close) and self.restored and self.settings is not None:
            self.settings.setValue(self.key+'/geometry',self.window.saveGeometry())
            from PySide6.QtWidgets import QSplitter
            for index,split in enumerate(self.window.findChildren(QSplitter)):
                if not split.property('ownState'):self.settings.setValue(self.key+'/split/'+str(index),split.saveState())
        return False

    def restore_splits(self):
        from PySide6.QtWidgets import QSplitter
        for index,split in enumerate(self.window.findChildren(QSplitter)):
            if split.property('ownState'):continue
            saved=self.settings.value(self.key+'/split/'+str(index))
            if saved:split.restoreState(saved)


def track_window(window,key=None):
    parent=window.parentWidget()
    while parent is not None and not hasattr(parent,'layout_settings'):parent=parent.parentWidget()
    settings=parent.layout_settings if parent is not None else None
    window._window_state=WindowState(window,key or type(window).__name__,settings)
