"""Geometry-only checks for accidental windows and empty settings page space."""
from PySide6.QtCore import QPoint, Qt, QObject, QEvent
from PySide6.QtWidgets import QApplication, QDialog, QAbstractItemView
from .ui.kit import Section, Heading
from .ui.latency import window_for


def settings_sections(dialog):
    """First three visible top-level cards, in window coordinates."""
    host=dialog.tabs.stack.currentWidget()
    result=[]
    for section in host.findChildren(Section):
        if not section.isVisibleTo(dialog):continue
        parent=section.parentWidget()
        while parent is not None and parent is not host:
            if isinstance(parent,Section):break
            parent=parent.parentWidget()
        if isinstance(parent,Section):continue
        position=section.mapTo(dialog,QPoint())
        if position.y()+section.height()<=0 or position.y()>=dialog.height():continue
        result.append(dict(title=section.title_label.text(),x=position.x(),y=position.y()))
    return sorted(result,key=lambda row:(row['y'],row['x']))[:3]


class SettingsFirstFrame(QObject):
    """Capture geometry at the first paint, before a delayed build can move it."""
    def __init__(self,dialog):
        super().__init__(dialog)
        self.dialog=dialog;self.sections=None;self.painted_at=None
        self.error=None
        host=dialog.tabs.stack.currentWidget()
        self.targets=[dialog,host.viewport(),*host.findChildren(Section)]
        for target in self.targets:target.installEventFilter(self)

    def eventFilter(self,watched,event):
        if event.type()==QEvent.Type.Paint:
            import time
            try:self.sections=settings_sections(self.dialog);self.painted_at=time.monotonic()
            except Exception as error:self.error=error
            for target in self.targets:target.removeEventFilter(self)
        return False

    def measure(self):
        import time
        if self.error:raise self.error
        if self.painted_at is None or time.monotonic()-self.painted_at<1:return None
        current=settings_sections(self.dialog)
        if [row['title'] for row in current]!=[row['title'] for row in self.sections]:
            raise AssertionError('Settings sections changed after the first picture.')
        movement=max((abs(row[key]-after[key]) for row,after in zip(self.sections,current) for key in ('x','y')),default=0)
        return dict(shift=movement,content_left=current[0]['x'] if current else None,
                    sections_first_picture=self.sections,sections_after_1s=current)


def foreign_windows(*expected):
    allowed = set(expected)
    for widget in tuple(allowed):
        while widget is not None:
            allowed.add(window_for(widget))
            widget = widget.parentWidget()
    rows = []
    for widget in QApplication.topLevelWidgets():
        if not widget.isVisible() or widget in allowed or isinstance(widget, QDialog): continue
        if widget.windowType() in (Qt.WindowType.Popup, Qt.WindowType.ToolTip): continue
        rows.append(dict(class_name=type(widget).__name__, title=widget.windowTitle(),
                         width=widget.width(), height=widget.height()))
    return sorted(rows, key=lambda row:(row['class_name'],row['title'],row['width'],row['height']))


def upper_space(dialog):
    hosts = dialog.__dict__.get('_page_hosts')
    if not hosts: return None
    host = dialog.tabs.stack.currentWidget()
    if host not in hosts.values(): return None
    viewport = host.viewport()
    tops = []
    for child in [*host.widget().findChildren(Section), *host.widget().findChildren(Heading), *host.widget().findChildren(QAbstractItemView)]:
        if not child.isVisibleTo(dialog): continue
        if isinstance(child, Section) and not child.header.isVisibleTo(dialog): continue
        if isinstance(child, Heading) and not child.text().strip():continue
        y = child.mapTo(viewport, QPoint()).y()
        if y+child.height()>0 and y<viewport.height(): tops.append(max(0,y))
    return min(tops) if tops else None


def window_metrics(dialog, *expected):
    result = dict(foreign_windows=foreign_windows(dialog, *expected))
    space = upper_space(dialog)
    if space is not None: result['upper_empty_space'] = space
    return result


def assert_window_metrics(dialog, data):
    if data['foreign_windows']: raise AssertionError('Foreign windows: '+str(data['foreign_windows']))
    if (dialog.isMaximized() or dialog.width()>=1200 and dialog.height()>=800) and data.get('upper_empty_space',0)>24:
        raise AssertionError(f'Settings: empty space at the top {data["upper_empty_space"]} px, at most 24 px.')
