"""Responsive settings navigation: side list or compact picker, one page stack."""
from .kit import Choice, ListWidget
from .theme import set_margins

from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QStackedWidget, QStyledItemDelegate, QStyleOptionViewItem, QStyle
from PySide6.QtCore import QObject, Qt, Signal,QSize
from .theme import color


class SettingsNavigationTexts(QObject):
    pass


class PageStack(QStackedWidget):
    """A hidden settings page must never change the visible page's geometry."""
    def sizeHint(self):
        return self.currentWidget().sizeHint() if self.currentWidget() else super().sizeHint()

    def minimumSizeHint(self):
        return self.currentWidget().minimumSizeHint() if self.currentWidget() else super().minimumSizeHint()


class NavigationDelegate(QStyledItemDelegate):
    def sizeHint(self,option,index):
        size=super().sizeHint(option,index);return QSize(size.width()+20,option.fontMetrics.lineSpacing()+14)
    def paint(self,painter,option,index):
        opt=QStyleOptionViewItem(option);self.initStyleOption(opt,index);selected=bool(opt.state&QStyle.StateFlag.State_Selected);opt.text=''
        opt.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem,opt,painter,opt.widget)
        painter.save();font=option.font;font.setBold(selected);painter.setFont(font);painter.setPen(color(opt.widget,'text'));painter.drawText(option.rect.adjusted(12,0,-8,0),Qt.AlignmentFlag.AlignVCenter,index.data())
        if selected:painter.fillRect(option.rect.left(),option.rect.top(),3,option.rect.height(),color(opt.widget,'selection_line'))
        painter.restore()

class SettingsNavigation(QWidget):
    page_changed=Signal(str)
    page_requested=Signal(str)
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        set_margins(layout, 'flat')
        self.picker = Choice()
        self.picker.hide()
        self.picker.setAccessibleName(SettingsNavigationTexts.tr("Settings category"))
        layout.addWidget(self.picker)
        row = QHBoxLayout()
        layout.addLayout(row, 1)
        self.navigation = ListWidget();self.navigation.setItemDelegate(NavigationDelegate(self.navigation))
        self.navigation.setAccessibleName(SettingsNavigationTexts.tr("Settings categories"))
        self.navigation.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.stack = PageStack()
        row.addWidget(self.navigation)
        row.addWidget(self.stack,1)
        self.navigation.currentRowChanged.connect(self.setCurrentIndex)
        self.picker.currentIndexChanged.connect(self.setCurrentIndex)

    def addTab(self, widget, label):
        self.stack.addWidget(widget)
        self.navigation.addItem(label)
        self.picker.addItem(label)
        self._navigation_width()
        if self.count() == 1:
            self.setCurrentIndex(0)

    def count(self):
        return self.stack.count()

    def _navigation_width(self):
        longest=max((self.navigation.fontMetrics().horizontalAdvance(self.navigation.item(i).text()) for i in range(self.navigation.count())),default=0)
        self.navigation.setFixedWidth(longest+36)

    def widget(self, index):
        return self.stack.widget(index)

    def tabText(self, index):
        return self.picker.itemText(index)

    def currentIndex(self):
        return self.stack.currentIndex()

    def setCurrentIndex(self, index):
        if not 0 <= index < self.count():
            return
        window=self.window()
        key=self.stack.widget(index).property('pageKey') or ''
        prepared=window.__dict__.get('_ready_page_sizes',{}).get(key)==(window.width(),window.height())
        from .settings_pages import builds_in_steps
        stepwise=hasattr(window,'_stepwise') and builds_in_steps(window,key)
        if self.isVisible() and not prepared and not stepwise and hasattr(window,'prepare_frame'):window.prepare_frame()
        import time
        from .latency import OpenMeasurement, _opening
        started=time.perf_counter();tasks=[];token=_opening.set(tasks)
        host=self.stack.widget(index)
        key=host.property('pageKey') or ''
        try:self.page_requested.emit(key)
        finally:_opening.reset(token)
        host=self.stack.widget(index)
        measurement=OpenMeasurement(host.viewport() if hasattr(host,'viewport') else host,'einstellungen/'+key,started)
        built=self.window().__dict__.get('_built_pages')
        if built is not None and key not in built:measurement.pending.add('page:'+key)
        for task in tasks:measurement.track(task)
        owner=self.window().__dict__.get('_open_measurement')
        if owner and not owner.reported:
            for task in tasks:owner.track(task)
        self.stack.setCurrentIndex(index)
        for widget, setter in (
            (self.navigation, self.navigation.setCurrentRow),
            (self.picker, self.picker.setCurrentIndex),
        ):
            widget.blockSignals(True)
            setter(index)
            widget.blockSignals(False)
        self.page_changed.emit(self.stack.currentWidget().property('pageKey') or '')

    def set_page(self, key):
        for index in range(self.count()):
            if self.widget(index).property('pageKey') == key:
                self.setCurrentIndex(index)
                return
        raise KeyError(key)

    def reorder(self, pages):
        self.navigation.blockSignals(True)
        self.picker.blockSignals(True)
        while self.stack.count():
            self.stack.removeWidget(self.stack.widget(0))
        self.navigation.clear()
        self.picker.clear()
        for key, label, widget in pages:
            widget.setProperty('pageKey', key)
            self.stack.addWidget(widget)
            self.navigation.addItem(label)
            self.picker.addItem(label)
        self.navigation.blockSignals(False)
        self.picker.blockSignals(False)
        self._navigation_width()
        self.setCurrentIndex(0)

    def showEvent(self,event):
        super().showEvent(event)
        self.navigation.ensurePolished()
        self._navigation_width()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 660
        self.navigation.setVisible(not compact)
        self.picker.setVisible(compact)
