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


class _Collector:
    """Reads the visible text of a widget and its children; one method per kind of widget."""

    def __init__(self, root, replacements, clean):
        self.root, self.replacements, self.clean = root, replacements, clean
        # The first matching kind counts.
        self.kinds = (
            (QLabel, self.label), (QAbstractButton, self.button), (QGroupBox, self.group),
            (QComboBox, self.combo_box), (QLineEdit, self.line_edit), ((QPlainTextEdit, QTextEdit), self.text_edit),
            (QAbstractSpinBox, self.spin_box), (QTabBar, self.tab_bar), (QTableView, self.table),
            (QTreeView, self.tree), (QListView, self.list), ((QMenu, QMenuBar), self.menu),
        )

    def normalize(self, value, *, rich=True, mnemonic=False):
        if value is None:
            return ""
        value = str(value)
        if rich:
            value = plain_text(value)
        if mnemonic:
            value = _caption(value)
        for original, replacement in self.replacements:
            value = value.replace(original, replacement)
        value = normalized(value)
        if self.clean is not None:
            value = self.clean(value)
        return value

    def add(self, result, key, value, **options):
        value = self.normalize(value, **options)
        if value.strip():
            result[key] = value

    def item_key(self, identity, caption):
        if not isinstance(identity, (str, int)) or identity == "":
            identity = self.normalize(caption, mnemonic=True)
        return "[" + _segment(str(identity)) + "]"

    def entry(self, path, identity, caption, **options):
        """Branch of a list entry or a heading: its key and its only text."""
        texts = {}
        self.add(texts, "", caption, **options)
        return path + self.item_key(identity, caption), texts

    def menu_entries(self, result, menu, path):
        branches = []
        for action in menu.actions():
            if not action.isVisible() or action.isSeparator() and not action.text():
                continue
            texts = {}
            self.add(texts, ".text", action.text(), mnemonic=True)
            self.add(texts, ".tooltip", action.toolTip())
            if action.menu():
                self.menu_entries(texts, action.menu(), ".menu")
            branches.append((path + self.item_key(action.objectName(), action.text()), texts))
        _merge(result, branches)

    def headers(self, result, path, header, model, orientation):
        if header is None or not header.isVisibleTo(self.root) or model is None:
            return
        _merge(result, [
            self.entry(path, model.headerData(index, orientation, Qt.ItemDataRole.UserRole),
                       model.headerData(index, orientation))
            for index in range(header.count()) if not header.isSectionHidden(index)
        ])

    def label(self, result, widget):
        self.add(result, ".text", widget.text(), rich=widget.textFormat() != Qt.TextFormat.PlainText)

    def button(self, result, widget):
        self.add(result, ".text", widget.text(), mnemonic=True)
        menu = getattr(widget, "menu", None)
        if menu and menu():
            self.menu_entries(result, menu(), ".menu")

    def group(self, result, widget):
        self.add(result, ".text", widget.title(), mnemonic=True)

    def combo_box(self, result, widget):
        self.add(result, ".placeholder", widget.placeholderText())
        _merge(result, [self.entry(".choice", widget.itemData(index), widget.itemText(index), rich=False)
                        for index in range(widget.count())])

    def line_edit(self, result, widget):
        self.add(result, ".placeholder", widget.placeholderText())
        if widget.echoMode() == QLineEdit.EchoMode.Normal:
            self.add(result, ".text", widget.text(), rich=False)

    def text_edit(self, result, widget):
        self.add(result, ".placeholder", widget.placeholderText())
        self.add(result, ".text", widget.toPlainText(), rich=False)

    def spin_box(self, result, widget):
        self.add(result, ".text", widget.text(), rich=False)

    def tab_bar(self, result, widget):
        tabs = []
        for index in range(widget.count()):
            if widget.isTabVisible(index):
                caption = widget.tabText(index)
                texts = {}
                self.add(texts, ".text", caption, mnemonic=True)
                self.add(texts, ".tooltip", widget.tabToolTip(index))
                self.add(texts, ".accessible_name", widget.accessibleTabName(index))
                tabs.append((".tab" + self.item_key(widget.tabData(index), caption), texts))
        _merge(result, tabs)

    def table(self, result, widget):
        self.headers(result, ".column", widget.horizontalHeader(), widget.model(), Qt.Orientation.Horizontal)
        self.headers(result, ".row", widget.verticalHeader(), widget.model(), Qt.Orientation.Vertical)

    def tree(self, result, widget):
        self.headers(result, ".column", widget.header(), widget.model(), Qt.Orientation.Horizontal)

    def list(self, result, widget):
        model, parent = widget.model(), widget.rootIndex()
        if model is None:
            return
        rows = (model.index(row, widget.modelColumn(), parent) for row in range(model.rowCount(parent))
                if not widget.isRowHidden(row))
        _merge(result, [self.entry(".choice", index.data(Qt.ItemDataRole.UserRole), index.data(), rich=False)
                        for index in rows])

    def menu(self, result, widget):
        self.menu_entries(result, widget, ".menu")

    def children(self, result, widget):
        branches = []
        # QObject.children: a widget class may shadow the method with its own attribute.
        for child in QObject.children(widget):
            if not isinstance(child, QWidget):
                continue
            if child.isWindow() or not child.isVisibleTo(self.root):
                continue
            if isinstance(widget, (QAbstractSpinBox, QComboBox)) and isinstance(child, QLineEdit):
                continue
            segment = _segment(child.objectName() or type(child).__name__)
            branches.append(("/" + segment, self.visit(child)))
        _merge(result, branches)

    def visit(self, widget):
        result = {}
        if widget.isWindow():
            self.add(result, ".title", widget.windowTitle())
        self.add(result, ".tooltip", widget.toolTip())
        self.add(result, ".accessible_name", widget.accessibleName())
        for kind, collect in self.kinds:
            if isinstance(widget, kind):
                collect(result, widget)
                break
        self.children(result, widget)
        return result


def widget_texts(root, *, replacements=(), clean=None):
    """Collect visible text by widget path, with explicit replacements for local paths.

    ``clean`` takes each text after the replacements and returns it with further volatile
    parts replaced; keys of same-named siblings are formed from the cleaned texts.

    Menu entries and combo choices are collected when their control is visible.
    Pass a separate popup as the root to capture its visible controls.
    """
    name = _segment(root.objectName()) or "root"
    return {name + key: value for key, value in _Collector(root, replacements, clean).visit(root).items()}
