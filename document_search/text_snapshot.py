"""Collect stable snapshots of visible Qt interface text."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
import re

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QComboBox, QGroupBox, QLabel, QLineEdit,
    QListView, QMenu, QMenuBar, QPlainTextEdit, QTabBar, QTableView, QTextEdit,
    QTreeView, QWidget,
)

from .snapshot_isolation import isolated  # noqa: F401  (shared frame of every snapshot)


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


def normalized(text):
    """Volatile parts as ``widget_texts`` records them: times and version-like numbers."""
    for pattern, replacement in _VOLATILE:
        text = pattern.sub(replacement, text)
    return text


def _caption(text):
    return re.sub(r"&(?!&)", "", text.replace("&&", "\0")).replace("\0", "&")


def _segment(value):
    return re.sub(r"[/%.~\[\]]", lambda match: f"%{ord(match[0]):03d}", value)


def _merge(result, branches):
    """Distinguish same-named branches without looking at their insertion order."""
    groups = defaultdict(list)
    for name, texts in branches:
        if texts:
            groups[name].append(texts)
    for name, group in groups.items():
        copies = Counter()
        for texts in group:
            key = name
            if len(group) > 1:
                encoded = json.dumps(texts, sort_keys=True, ensure_ascii=False).encode("utf-8")
                digest = int.from_bytes(sha256(encoded).digest()[:8], "big")
                key += f"~{digest}"
                copies[key] += 1
                if copies[key] > 1:
                    key += f"~{copies[key]}"
            result.update((key + suffix, value) for suffix, value in texts.items())


def widget_texts(root, *, replacements=(), clean=None):
    """Collect visible text by widget path, with explicit replacements for local paths.

    ``clean`` takes each text after the replacements and returns it with further volatile
    parts replaced; keys of same-named siblings are formed from the cleaned texts.

    Menu entries and combo choices are collected when their control is visible.
    Pass a separate popup as the root to capture its visible controls.
    """
    def normalize(value, *, rich=True, mnemonic=False):
        if value is None:
            return ""
        value = str(value)
        if rich:
            value = plain_text(value)
        if mnemonic:
            value = _caption(value)
        for original, replacement in replacements:
            value = value.replace(original, replacement)
        for pattern, replacement in _VOLATILE:
            value = pattern.sub(replacement, value)
        if clean is not None:
            value = clean(value)
        return value

    def add(result, key, value, **options):
        value = normalize(value, **options)
        if value.strip():
            result[key] = value

    def item_key(identity, caption):
        if not isinstance(identity, (str, int)) or identity == "":
            identity = normalize(caption, mnemonic=True)
        return "[" + _segment(str(identity)) + "]"

    def menu_entries(result, menu, path):
        branches = []
        for action in menu.actions():
            if not action.isVisible() or action.isSeparator() and not action.text():
                continue
            texts = {}
            add(texts, ".text", action.text(), mnemonic=True)
            add(texts, ".tooltip", action.toolTip())
            if action.menu():
                menu_entries(texts, action.menu(), ".menu")
            identity = action.objectName()
            branches.append((path + item_key(identity, action.text()), texts))
        _merge(result, branches)

    def headers(result, path, header, model, orientation):
        if header is not None and header.isVisibleTo(root) and model is not None:
            branches = []
            for index in range(header.count()):
                if not header.isSectionHidden(index):
                    caption = model.headerData(index, orientation)
                    identity = model.headerData(index, orientation, Qt.ItemDataRole.UserRole)
                    texts = {}
                    add(texts, "", caption)
                    branches.append((path + item_key(identity, caption), texts))
            _merge(result, branches)

    def visit(widget):
        result = {}

        def record(key, value, **options):
            add(result, key, value, **options)

        if widget.isWindow():
            record(".title", widget.windowTitle())
        record(".tooltip", widget.toolTip())
        record(".accessible_name", widget.accessibleName())
        if isinstance(widget, QLabel):
            record(".text", widget.text(), rich=widget.textFormat() != Qt.TextFormat.PlainText)
        elif isinstance(widget, QAbstractButton):
            record(".text", widget.text(), mnemonic=True)
            menu = getattr(widget, "menu", None)
            if menu and menu():
                menu_entries(result, menu(), ".menu")
        elif isinstance(widget, QGroupBox):
            record(".text", widget.title(), mnemonic=True)
        elif isinstance(widget, QComboBox):
            record(".placeholder", widget.placeholderText())
            choices = []
            for index in range(widget.count()):
                caption = widget.itemText(index)
                texts = {}
                add(texts, "", caption, rich=False)
                choices.append((".choice" + item_key(widget.itemData(index), caption), texts))
            _merge(result, choices)
        elif isinstance(widget, QLineEdit):
            record(".placeholder", widget.placeholderText())
            if widget.echoMode() == QLineEdit.EchoMode.Normal:
                record(".text", widget.text(), rich=False)
        elif isinstance(widget, (QPlainTextEdit, QTextEdit)):
            record(".placeholder", widget.placeholderText())
            record(".text", widget.toPlainText(), rich=False)
        elif isinstance(widget, QAbstractSpinBox):
            record(".text", widget.text(), rich=False)
        elif isinstance(widget, QTabBar):
            tabs = []
            for index in range(widget.count()):
                if widget.isTabVisible(index):
                    caption = widget.tabText(index)
                    texts = {}
                    add(texts, ".text", caption, mnemonic=True)
                    add(texts, ".tooltip", widget.tabToolTip(index))
                    add(texts, ".accessible_name", widget.accessibleTabName(index))
                    tabs.append((".tab" + item_key(widget.tabData(index), caption), texts))
            _merge(result, tabs)
        elif isinstance(widget, QTableView):
            headers(result, ".column", widget.horizontalHeader(), widget.model(), Qt.Orientation.Horizontal)
            headers(result, ".row", widget.verticalHeader(), widget.model(), Qt.Orientation.Vertical)
        elif isinstance(widget, QTreeView):
            headers(result, ".column", widget.header(), widget.model(), Qt.Orientation.Horizontal)
        elif isinstance(widget, QListView) and widget.model() is not None:
            model, parent = widget.model(), widget.rootIndex()
            choices = []
            for row in range(model.rowCount(parent)):
                if not widget.isRowHidden(row):
                    index = model.index(row, widget.modelColumn(), parent)
                    caption = index.data()
                    texts = {}
                    add(texts, "", caption, rich=False)
                    choices.append((".choice" + item_key(index.data(Qt.ItemDataRole.UserRole), caption), texts))
            _merge(result, choices)
        elif isinstance(widget, (QMenu, QMenuBar)):
            menu_entries(result, widget, ".menu")

        children = []
        # QObject.children: a widget class may shadow the method with its own attribute.
        for child in QObject.children(widget):
            if not isinstance(child, QWidget):
                continue
            if child.isWindow() or not child.isVisibleTo(root):
                continue
            if isinstance(widget, (QAbstractSpinBox, QComboBox)) and isinstance(child, QLineEdit):
                continue
            segment = _segment(child.objectName() or type(child).__name__)
            children.append(("/" + segment, visit(child)))
        _merge(result, children)
        return result

    name = _segment(root.objectName()) or "root"
    return {name + key: value for key, value in visit(root).items()}
