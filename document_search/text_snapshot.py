"""Collect stable snapshots of visible Qt interface text."""

from collections import Counter
import re
from urllib.parse import quote

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QComboBox, QGroupBox, QLabel, QLineEdit,
    QListView, QMenu, QMenuBar, QPlainTextEdit, QTabBar, QTableView, QTextEdit,
    QTreeView, QWidget,
)


_HTML = re.compile(r"</?[A-Za-z][A-Za-z0-9]*(?:\s[^<>]*)?\s*/?>|<!DOCTYPE\s", re.I)
_VOLATILE = (
    (re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"), "[time]"),
    (re.compile(r"\b\d+(?:[.,]\d+)?(?=\s+(?:ms|s|min)\b)"), "[time]"),
    (re.compile(r"\b[vV]?\d+(?:\.\d+){2,}(?:[-+][\w.-]+)?\b"), "[version]"),
)


def plain_text(text):
    """Keep the text of HTML labels and tooltips, including paragraph breaks."""
    if _HTML.search(text):
        document = QTextDocument()
        document.setHtml(text)
        return document.toPlainText()
    return text


def _caption(text):
    return re.sub(r"&(?!&)", "", text.replace("&&", "\0")).replace("\0", "&")


def _children(widget):
    children = [child for child in widget.children() if isinstance(child, QWidget)]
    names = [child.objectName() or type(child).__name__ for child in children]
    totals = Counter(names)
    positions = Counter()
    for child, name in zip(children, names):
        index = positions[name]
        positions[name] += 1
        segment = quote(name, safe="")
        if not child.objectName() or totals[name] > 1:
            segment += f"[{index}]"
        yield child, segment


def widget_texts(root, *, replacements=()):
    """Collect visible text by widget path, with explicit replacements for local paths.

    Menu entries and combo choices are collected when their control is visible.
    Pass a separate popup as the root to capture its visible controls.
    """
    result = {}

    def add(key, value, *, rich=True, mnemonic=False):
        if value is None:
            return
        value = str(value)
        if rich:
            value = plain_text(value)
        if mnemonic:
            value = _caption(value)
        for original, replacement in replacements:
            value = value.replace(original, replacement)
        for pattern, replacement in _VOLATILE:
            value = pattern.sub(replacement, value)
        if value.strip():
            result[key] = value

    def menu_entries(menu, path):
        for index, action in enumerate(menu.actions()):
            if not action.isVisible() or action.isSeparator() and not action.text():
                continue
            key = f"{path}[{index}]"
            add(f"{key}.text", action.text(), mnemonic=True)
            add(f"{key}.tooltip", action.toolTip())
            if action.menu():
                menu_entries(action.menu(), f"{key}.menu")

    def headers(path, header, model, orientation):
        if header is not None and header.isVisibleTo(root) and model is not None:
            for index in range(header.count()):
                if not header.isSectionHidden(index):
                    add(f"{path}[{index}]", model.headerData(index, orientation))

    def visit(widget, path):
        if widget.isWindow():
            add(f"{path}.title", widget.windowTitle())
        add(f"{path}.tooltip", widget.toolTip())
        add(f"{path}.accessible_name", widget.accessibleName())
        if isinstance(widget, QLabel):
            add(f"{path}.text", widget.text(), rich=widget.textFormat() != Qt.TextFormat.PlainText)
        elif isinstance(widget, QAbstractButton):
            add(f"{path}.text", widget.text(), mnemonic=True)
            menu = getattr(widget, "menu", None)
            if menu and menu():
                menu_entries(menu(), f"{path}.menu")
        elif isinstance(widget, QGroupBox):
            add(f"{path}.text", widget.title(), mnemonic=True)
        elif isinstance(widget, QComboBox):
            add(f"{path}.placeholder", widget.placeholderText())
            for index in range(widget.count()):
                add(f"{path}.choice[{index}]", widget.itemText(index), rich=False)
        elif isinstance(widget, QLineEdit):
            add(f"{path}.placeholder", widget.placeholderText())
            if widget.echoMode() == QLineEdit.EchoMode.Normal:
                add(f"{path}.text", widget.text(), rich=False)
        elif isinstance(widget, (QPlainTextEdit, QTextEdit)):
            add(f"{path}.placeholder", widget.placeholderText())
            add(f"{path}.text", widget.toPlainText(), rich=False)
        elif isinstance(widget, QAbstractSpinBox):
            add(f"{path}.text", widget.text(), rich=False)
        elif isinstance(widget, QTabBar):
            for index in range(widget.count()):
                if widget.isTabVisible(index):
                    add(f"{path}.tab[{index}].text", widget.tabText(index), mnemonic=True)
                    add(f"{path}.tab[{index}].tooltip", widget.tabToolTip(index))
                    add(f"{path}.tab[{index}].accessible_name", widget.accessibleTabName(index))
        elif isinstance(widget, QTableView):
            headers(f"{path}.column", widget.horizontalHeader(), widget.model(), Qt.Orientation.Horizontal)
            headers(f"{path}.row", widget.verticalHeader(), widget.model(), Qt.Orientation.Vertical)
        elif isinstance(widget, QTreeView):
            headers(f"{path}.column", widget.header(), widget.model(), Qt.Orientation.Horizontal)
        elif isinstance(widget, QListView) and widget.model() is not None:
            model, parent = widget.model(), widget.rootIndex()
            for row in range(model.rowCount(parent)):
                if not widget.isRowHidden(row):
                    index = model.index(row, widget.modelColumn(), parent)
                    add(f"{path}.choice[{row}]", index.data(), rich=False)
        elif isinstance(widget, (QMenu, QMenuBar)):
            menu_entries(widget, f"{path}.menu")

        for child, segment in _children(widget):
            if child.isWindow() or not child.isVisibleTo(root):
                continue
            if isinstance(widget, (QAbstractSpinBox, QComboBox)) and isinstance(child, QLineEdit):
                continue
            visit(child, f"{path}/{segment}")

    visit(root, quote(root.objectName(), safe="") or "root")
    return result
