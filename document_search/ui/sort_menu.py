"""Persistent commands for sorting the results table."""
from PySide6.QtCore import QObject, QSignalBlocker, Qt, Slot
from PySide6.QtGui import QAction, QActionGroup


class SortMenuTexts(QObject):
    pass


RELEVANCE = 5


class SortMenu(QObject):
    def __init__(self, window, menu):
        super().__init__(window)
        self.menu = menu
        self.table = window.table
        self.proxy = window.proxy
        self.columns = {}
        group = QActionGroup(self)
        for label, column in [(SortMenuTexts.tr("Name"), 0), (SortMenuTexts.tr("Date"), 4), (SortMenuTexts.tr("Size"), 3), (SortMenuTexts.tr("Type"), 1), (SortMenuTexts.tr("Relevance"), RELEVANCE)]:
            action = QAction(label, self)
            action.setData(column)
            action.setCheckable(True)
            group.addAction(action)
            menu.addAction(action)
            action.triggered.connect(self.sort_by_column)
            self.columns[column] = action
        self.descending = QAction(SortMenuTexts.tr("Descending"), self)
        self.descending.setCheckable(True)
        menu.addAction(self.descending)
        self.descending.toggled.connect(self.sort_direction)
        header = self.table.horizontalHeader()
        header.sortIndicatorChanged.connect(self.sync_sort)
        self.sync_sort(self.proxy.inner.sortColumn(), header.sortIndicatorOrder())

    @Slot()
    def sort_by_column(self):
        self.table.sortByColumn(self.sender().data(), self.table.horizontalHeader().sortIndicatorOrder())

    @Slot(bool)
    def sort_direction(self, checked):
        direction = Qt.SortOrder.DescendingOrder if checked else Qt.SortOrder.AscendingOrder
        self.table.sortByColumn(self.proxy.inner.sortColumn(), direction)

    @Slot(int, Qt.SortOrder)
    def sync_sort(self, column, order):
        # Auftrag 44 K2: ohne Sortierspalte (dritter Klick auf den Kopf) gilt die Relevanz.
        column = RELEVANCE if column < 0 else column
        for value, action in self.columns.items():
            action.setChecked(value == column)
        with QSignalBlocker(self.descending):
            self.descending.setChecked(order == Qt.SortOrder.DescendingOrder)
