"""Common popup for spelling, history and saved searches."""

from .theme import set_enabled

from PySide6.QtCore import Qt,Signal,QEvent,QCoreApplication,QObject,QModelIndex,QSize,QRectF
from PySide6.QtGui import QKeyEvent, QStandardItem, QStandardItemModel, QTextDocument
from PySide6.QtWidgets import QCompleter,QMenu,QStyledItemDelegate,QStyle,QStyleOptionViewItem
from PySide6.QtGui import QPalette
from .theme import color,SPACE
from .kit import icons, tokens
from .history_presentation import history_time
from difflib import SequenceMatcher
import json
import html


class SuggestionPopupTexts(QObject):
    pass


class SuggestionCompleter(QCompleter):
    remove_requested=Signal(object)
    clear_requested=Signal()
    all_requested=Signal()
    def __init__(self, parent):
        self.items = QStandardItemModel(parent)
        super().__init__(self.items, parent)
        self.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.history_mode=False
        self.history_selected = False
        self.setMaxVisibleItems(11)
        self.popup().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.popup().customContextMenuRequested.connect(self.context_menu)
        self.popup().installEventFilter(self)
        self.popup().setItemDelegate(HistoryDelegate(self.popup()))

    def context_menu(self,position):
        index=self.popup().indexAt(position)
        entry=index.data(int(Qt.ItemDataRole.UserRole)+1)
        menu=QMenu(self.popup())
        remove=menu.addAction(SuggestionPopupTexts.tr("Remove this history entry"))
        set_enabled(remove, isinstance(entry,dict) and 'history' in entry, SuggestionPopupTexts.tr("Only entries from local history can be removed."))
        remove.triggered.connect(lambda:self.remove_requested.emit(entry['history']))
        all_entries=menu.addAction(SuggestionPopupTexts.tr("Show all …"));all_entries.triggered.connect(self.all_requested.emit)
        menu.exec(self.popup().viewport().mapToGlobal(position));menu.deleteLater()

    def activate_spelling(self):
        popup = self.popup()
        if self.history_mode or not popup.isVisible():
            return False
        index = popup.currentIndex()
        payload = index.data(int(Qt.ItemDataRole.UserRole) + 1)
        if not isinstance(payload, dict) or 'spelling' not in payload:
            return False
        popup.hide()
        self.activated[QModelIndex].emit(index)
        return True

    def eventFilter(self,watched,event):
        # Unter Windows gehen Tasten bei offener Liste an das Popup, unter
        # Linux/offscreen an das Suchfeld; beide Wege gleich behandeln.
        if event.type() != QEvent.Type.KeyPress:
            return super().eventFilter(watched, event)
        popup = self.popup()
        if (watched in (self.widget(), popup) and event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.activate_spelling()):
            return True
        if (watched in (self.widget(), popup) and self.history_mode and popup.isVisible()
                and event.type() == QEvent.Type.KeyPress):
            key = event.key()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                # Getippter Text hat Vorrang; ein leeres Feld hat nichts zu schützen.
                typed = self.widget() is not None and self.widget().text().strip()
                if not self.history_selected and typed:
                    popup.hide()
                    self.history_mode = False
                    if watched is popup and self.widget() is not None:
                        QCoreApplication.sendEvent(self.widget(), QKeyEvent(
                            QEvent.Type.KeyPress, key, event.modifiers(), event.text()))
                        return True
                    return False
            elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
                if event.modifiers() == Qt.KeyboardModifier.NoModifier:
                    self.history_selected = True
            elif event.text() or key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
                self.history_selected = False
        if watched is self.popup() and event.type()==QEvent.Type.KeyPress and event.key()==Qt.Key.Key_Delete:
            if event.modifiers()&Qt.KeyboardModifier.ControlModifier:self.all_requested.emit()
            else:
                value=self.popup().currentIndex().data(int(Qt.ItemDataRole.UserRole)+1)
                if isinstance(value,dict) and 'history' in value:self.remove_requested.emit(value['history'])
            return True
        return super().eventFilter(watched,event)

    def pathFromIndex(self, index):
        payload=index.data(int(Qt.ItemDataRole.UserRole)+1)
        if isinstance(payload, dict):
            return self.widget().text()
        # Verlauf: Markieren (Maus, Pfeiltaste) überschreibt den getippten Text
        # nicht; erst das Übernehmen lädt den Eintrag (Testlauf 0.41.2, 242).
        return index.data(Qt.ItemDataRole.UserRole) or ""

    def add_history_footer(self, *, grouped=False):
        item = QStandardItem(SuggestionPopupTexts.tr("Show all searches …") if grouped else SuggestionPopupTexts.tr("Show all …"))
        item.setEditable(False)
        if grouped:
            item.setToolTip(SuggestionPopupTexts.tr("Arrows select · Enter applies · Esc closes"))
            item.setData(SuggestionPopupTexts.tr("Arrows · Enter · Esc"), int(Qt.ItemDataRole.UserRole) + 2)
        item.setData({'history_all':True},int(Qt.ItemDataRole.UserRole)+1)
        self.items.appendRow(item)

    def update(self, proposals, *, grouped=False):
        self.history_selected = False
        self.items.clear()
        seen = set()
        last_group = None
        for proposal in proposals:
            text, source = proposal[:2]
            payload=proposal[2] if len(proposal)>2 else None
            key=(text,json.dumps(payload,sort_keys=True,ensure_ascii=False))
            if key in seen:
                continue
            seen.add(key)
            caption=proposal[3] if len(proposal)>3 else text
            history=payload.get('history') if isinstance(payload,dict) else None
            if grouped:
                if source != last_group:
                    title = {
                        "spelling": SuggestionPopupTexts.tr("Did you mean"),
                        "history": SuggestionPopupTexts.tr("Recently searched"),
                        "saved": SuggestionPopupTexts.tr("My searches"),
                    }[source]
                    header = QStandardItem(title)
                    font = header.font()
                    font.setBold(True)
                    header.setFont(font)
                    header.setFlags(Qt.ItemFlag.NoItemFlags)
                    self.items.appendRow(header)
                    last_group = source
                item = QStandardItem(caption if source != 'history' or history is None else text or SuggestionPopupTexts.tr("Search with filters only"))
                icon = {'spelling': 'edit', 'history': 'history', 'saved': 'star'}[source]
                item.setIcon(icons.icon(icon, self.widget()))
                stamp = history_time(history) if history is not None else (
                    SuggestionPopupTexts.tr("Enter: search for this") if source == 'spelling' else
                    SuggestionPopupTexts.tr("saved") if source == 'saved' else '')
                item.setData(stamp, int(Qt.ItemDataRole.UserRole) + 2)
                if payload.get('empty'):
                    item.setFlags(Qt.ItemFlag.NoItemFlags)
            else:
                item = QStandardItem((text or SuggestionPopupTexts.tr("Search with filters only")) if history is not None
                                     else " · ".join((source, caption)))
                if history is not None:
                    item.setData(history_time(history), int(Qt.ItemDataRole.UserRole) + 2)
            tooltip=proposal[4] if len(proposal)>4 else item.text()
            display_tooltip = "<qt>" + html.escape(tooltip).replace("\n", "<br>") + "</qt>"
            item.setToolTip(display_tooltip)
            item.setEditable(False)
            item.setData(text, Qt.ItemDataRole.UserRole)
            item.setData(
                proposal[2] if len(proposal) > 2 else None,
                int(Qt.ItemDataRole.UserRole) + 1,
            )
            self.items.appendRow(item)
        if grouped and self.items.rowCount():
            self.add_history_footer(grouped=True)


class HistoryDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        return QSize(size.width(), max(size.height(), tokens.HEIGHT_CONTROL))

    def paint(self,painter,option,index):
        stamp=index.data(int(Qt.ItemDataRole.UserRole)+2)
        if stamp is None:return super().paint(painter,option,index)
        styled=QStyleOptionViewItem(option);self.initStyleOption(styled,index)
        text=styled.text;styled.text='';widget=styled.widget or self.parent()
        widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem,styled,painter,widget)
        painter.save();painter.setFont(option.font)
        width=option.fontMetrics.horizontalAdvance(stamp)+SPACE*2
        selected=bool(option.state&QStyle.StateFlag.State_Selected)
        painter.setPen(option.palette.color(QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text))
        left = SPACE + (tokens.ICON_SIZE + SPACE if not styled.icon.isNull() else 0)
        area = option.rect.adjusted(left, 0, -width, 0)
        payload = index.data(int(Qt.ItemDataRole.UserRole) + 1) or {}
        edits = payload.get('edits') or ((payload['edit'],) if 'edit' in payload else ())
        if edits and option.fontMetrics.horizontalAdvance(text) <= area.width():
            original, _ = payload['spelling']
            palette = tokens.palette(widget)
            fragments = []
            position = 0
            for start, end, replacement in sorted(edits):
                fragments.append(html.escape(original[position:start]))
                for tag, _, _, left, right in SequenceMatcher(None, original[start:end], replacement).get_opcodes():
                    chunk = html.escape(replacement[left:right])
                    if tag != 'equal':
                        chunk = f'<span style="background-color:{palette.mark};color:{palette.mark_text}">{chunk}</span>'
                    fragments.append(chunk)
                position = end
            fragments.append(html.escape(original[position:]))
            document = QTextDocument()
            document.setDocumentMargin(0)
            document.setDefaultFont(option.font)
            document.setHtml(f'<span style="color:{painter.pen().color().name()}">{"".join(fragments)}</span>')
            painter.save()
            painter.translate(area.left(), area.top() + (area.height() - document.size().height()) / 2)
            document.drawContents(painter, QRectF(0, 0, area.width(), area.height()))
            painter.restore()
        else:
            painter.drawText(area, Qt.AlignmentFlag.AlignVCenter,
                             option.fontMetrics.elidedText(text, Qt.TextElideMode.ElideRight, area.width()))
        painter.setPen(color(widget,'muted'))
        painter.drawText(option.rect.adjusted(0,0,-SPACE,0),Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,stamp)
        painter.restore()
