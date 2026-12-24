"""User-facing cache counts with separate technical details; no total correction."""
from .kit import Button, ButtonRow, ScrollPane

from .theme import set_margins, set_spacing

from PySide6.QtCore import QEvent, Qt, QSize, Signal, QObject
from PySide6.QtWidgets import QWidget, QHBoxLayout, QLabel, QDialog, QVBoxLayout, QSizePolicy


from ..formatting import number
from .kit import tokens, ElidedLabel


class ResultsStatusTexts(QObject):
    pass


class CountHeading(ElidedLabel):
    """Compact heading can shrink without forcing the window beyond its screen."""
    def minimumSizeHint(self):
        return QSize(0, self.fontMetrics().lineSpacing())


class FooterSlot(QWidget):
    """Keep content updates inside a geometry set by the footer.

    ``follow_visibility=True`` (Runde N2): the slot is shown and hidden with its content, so a
    hidden progress bar leaves no gap in the footer; value and text updates still stay inside."""
    def __init__(self, content, *, follow_visibility=False):
        super().__init__()
        self.content = content
        self.setSizePolicy(content.sizePolicy())
        self.setMinimumSize(content.minimumSize())
        self.setMaximumSize(content.maximumSize())
        self._size_hint = content.sizeHint()
        content.setParent(self)
        if follow_visibility:
            self.setVisible(not content.isHidden())
            content.installEventFilter(self)

    def eventFilter(self, watched, event):
        if watched is self.content and event.type() in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent):
            if self.isHidden() != watched.isHidden():
                self.setVisible(not watched.isHidden())
        return super().eventFilter(watched, event)

    def sizeHint(self):
        return QSize(self._size_hint)

    def resizeEvent(self, event):
        self.content.setGeometry(self.rect())
        super().resizeEvent(event)


class CountSummary(ElidedLabel):
    """Shorten the source name or elide the count within its reserved width."""
    font_changed = Signal()

    def __init__(self):
        super().__init__(ResultsStatusTexts.tr("Displayed: 0 · Loaded: 0"))
        self.presentation = None
        self.setWordWrap(False)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(ResultsStatusTexts.tr("Displayed and loaded results, Universal Search and Drive"))

    def reserved_width(self):
        #: Longest expected text; only its width is used.
        sample = ResultsStatusTexts.tr("Displayed: 888.888 · Loaded: 888.888 · US: at least 888.888 files")
        return self.fontMetrics().horizontalAdvance(sample)

    def minimumSizeHint(self):
        return QSize(0, self.fontMetrics().lineSpacing())

    def present(self, presentation):
        self.presentation = presentation
        self.refresh_text()

    def refresh_text(self):
        if self.presentation is None:
            return
        full = self.presentation.summary()
        compact = self.fontMetrics().horizontalAdvance(full) > self.width()
        text = self.presentation.summary(compact=True) if compact else full
        if full != self.accessibleDescription():
            self.setAccessibleDescription(full)
        if text != self.text():
            self.setText(text)
            self.setToolTip('')

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.font_changed.emit()

    def resizeEvent(self, event):
        self.refresh_text()
        super().resizeEvent(event)


class SearchResultsStatus(QWidget):
    def __init__(self, details, parent=None, *, progress=None, state=None, buttons=()):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        set_margins(layout, 'flat')
        # Auftrag 44 Runde 2 (1): Abstände wie in der übrigen Fußzeile (auch „Details“ zu den Ladeknöpfen).
        layout.setSpacing(tokens.SPACE_S)
        self.summary = CountSummary()
        self.summary.setToolTip('')
        self.summary_slot = FooterSlot(self.summary)
        self.summary.font_changed.connect(self.resize_summary)
        self.resize_summary()
        self.summary.show()
        self.details_button = Button(ResultsStatusTexts.tr("Details"))
        self.details_button.setAutoDefault(False)
        self.details_button.setDefault(False)
        self.details_button.setObjectName('resultDetailsButton')
        self.details_button.clicked.connect(self.open_details)
        # Runde 2 (1): Zählung (dehnt sich, kürzt), Zustandstext, Ladebalken, „Details“, Ladeknöpfe. Nichts hält
        # Platz, wenn es verborgen ist (Runde N2); „Details“ steht direkt links der Ladeknöpfe und rückt nur,
        # wenn diese erscheinen oder verschwinden. Zustandstext und Ladebalken nehmen der Zählung Platz.
        layout.addWidget(self.summary_slot, 1)
        self.state = state
        self.load_buttons = tuple(buttons)
        if state is not None:
            layout.addWidget(state)
        if progress is not None:
            layout.addWidget(FooterSlot(progress, follow_visibility=True))
        layout.addWidget(self.details_button)
        for button in self.load_buttons:
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.details = details
        self.details.hide()
        self.extra = ""

    def side_widgets(self):
        """Zustandstext und Ladeknöpfe, die bis Punkt 12 der Runde 1 rechts in der Fußzeile standen."""
        return tuple(widget for widget in (self.state, *self.load_buttons) if widget is not None)

    def side_width(self):
        """Breite der sichtbaren Seitenteile samt Abständen (für ``ResultsFooter.wants_stack`` wie vorher)."""
        widths = [widget.sizeHint().width() for widget in self.side_widgets() if not widget.isHidden()]
        return sum(widths) + self.layout().spacing() * len(widths)

    def resize_summary(self):
        summary = self.summary
        height = max(summary.fontMetrics().lineSpacing(), summary.heightForWidth(max(1, summary.width())))
        self.summary_slot.setFixedHeight(height)

    def present(
        self,
        *,
        files,
        folders,
        visible,
        total,
        loading,
        incomplete,
        mismatch,
        variants=1,
        native_counts=None,
        count_state="not_requested",
        count_error="",
        end_state="not_observed",
        presentation=None,
    ):
        from ..search.count_presentation import CountPresentation
        presentation = presentation or CountPresentation(files, folders, visible=visible,
            native_file=native_counts.file if native_counts else None, count_state=count_state,
            count_error=count_error, variants=variants, loading=loading, incomplete=incomplete)
        self.summary.present(presentation)
        self.extra = presentation.heading()
        if presentation.universal_applicable:
            self.extra += (
                ResultsStatusTexts.tr("\nTechnical Search.total: %1 (without checking permissions, not the result count)\nEnd of results: ").replace("%1", number(total))
                + (ResultsStatusTexts.tr("observed") if end_state == "observed" else
                   ResultsStatusTexts.tr("checking") if end_state == "checking" else ResultsStatusTexts.tr("not confirmed"))
                + ResultsStatusTexts.tr("\nNative counting and the end of results are checked independently.")
                + ResultsStatusTexts.tr("\nSearch.total counts index entries without checking permissions; use the native file count for the signed-in user.")
            )
            if mismatch:
                self.extra += ResultsStatusTexts.tr("\nThe confirmed native file count differs from the files loaded for the original search.")
            if count_error:
                self.extra += ResultsStatusTexts.tr("\nReason the Indicate count is missing: %1").replace("%1", count_error)
            if native_counts is not None:
                self.extra += ResultsStatusTexts.tr("\nNative Indicate counters: %1").replace("%1", ", ".join(
                    f"{key}={number(value)}" for key, value in native_counts.to_dict().items()
                ))
            if variants > 1:
                self.extra += ResultsStatusTexts.tr("\nThe DSM counter applies to the original search. Search variants run: %1.").replace("%1", number(variants))

    def open_details(self):
        trace=getattr(self.window(),'activity',None)
        if trace:
            trace.record('dialog_open',state='result_details',origin='button' if self.sender() is self.details_button else 'direct',widget=(trace.last_input or {}).get('widget',type(self).__name__),reason=(trace.last_input or {}).get('event','no_input'))
        dialog = QDialog(self)
        if trace:
            trace.record('dialog_parent', state='result_details', widget=type(dialog).__name__, origin=type(self).__name__)
        dialog.setWindowTitle(ResultsStatusTexts.tr("Result details"))
        layout = QVBoxLayout(dialog)
        label = QLabel(self.extra)
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setMinimumWidth(0)
        scroll = ScrollPane(parent=dialog, surface='window')
        scroll.setWidgetResizable(True)
        scroll.setWidget(label)
        layout.addWidget(scroll, 1)
        close = Button(ResultsStatusTexts.tr("Close"))
        close.clicked.connect(dialog.reject)
        layout.addWidget(ButtonRow([close]))
        available = dialog.screen().availableGeometry()
        dialog.resize(
            min(dialog.fontMetrics().horizontalAdvance('M') * 66, int(available.width() * .9)),
            min(dialog.fontMetrics().lineSpacing() * 25, int(available.height() * .75))
        )
        dialog.exec()


class ResultsFooter(QWidget):
    """Keep counts wide enough to read; move controls to a second row if needed."""
    def __init__(self, results, controls, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QGridLayout
        self.results = results
        self.controls = QWidget(self)
        row = QHBoxLayout(self.controls)
        set_margins(row, 'flat');row.setSpacing(tokens.SPACE_S)
        row.addStretch(1)
        for widget in controls:
            row.addWidget(widget,0,Qt.AlignmentFlag.AlignVCenter)
        self.grid = QGridLayout(self)
        set_margins(self.grid, 'flat')
        self.grid.setSpacing(tokens.SPACE_S)
        self.stacked = None
        self.results.summary.font_changed.connect(self.arrange)
        for widget in self.results.side_widgets():
            widget.installEventFilter(self)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.arrange()

    def wants_stack(self, width):
        # Progress shares the summary space. Its visibility does not switch the footer to two rows.
        # Runde 2 (1): Zustandstext und Ladeknöpfe zählen wie vor Punkt 12 nur sichtbar mit.
        details = self.results.details_button
        counts = (self.results.summary.reserved_width() + self.results.layout().spacing()
                  + max(details.minimumWidth(), details.minimumSizeHint().width()) + self.results.side_width())
        return width < counts + self.grid.spacing() + self.controls.sizeHint().width()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent):
            self.arrange()
        return super().eventFilter(watched, event)

    def arrange(self):
        stacked = self.wants_stack(self.width())
        if self.stacked == stacked:
            return
        self.stacked = stacked
        self.grid.removeWidget(self.results)
        self.grid.removeWidget(self.controls)
        if stacked:
            self.grid.addWidget(self.results, 0, 0, 1, 2, Qt.AlignmentFlag.AlignVCenter)
            self.grid.addWidget(self.controls, 1, 0, 1, 2, Qt.AlignmentFlag.AlignVCenter)
        else:
            self.grid.addWidget(self.results, 0, 0, Qt.AlignmentFlag.AlignVCenter)
            self.grid.addWidget(self.controls, 0, 1, Qt.AlignmentFlag.AlignVCenter)
        self.grid.setColumnStretch(0, 1)
        height = self.heightForWidth(self.width())
        self.setFixedHeight(height)
        from PySide6.QtWidgets import QStatusBar
        if isinstance(bar := self.parentWidget(), QStatusBar):
            bar.setFixedHeight(height + 4)
        self.updateGeometry()

    def moveEvent(self,event):
        super().moveEvent(event)
        from PySide6.QtWidgets import QStatusBar
        bar=self.parentWidget()
        if isinstance(bar,QStatusBar):
            top=(bar.height()-self.height())//2
            if self.y()!=top:self.move(self.x(),top)

    def resizeEvent(self, event):
        self.arrange()
        super().resizeEvent(event)

    def hasHeightForWidth(self):
        # QStatusBar asks with its initial, almost zero minimum width.
        # Arrange at the real width and publish that measured fixed height.
        return False

    def heightForWidth(self, width):
        if self.wants_stack(width):
            return 2 * tokens.HEIGHT_CONTROL + self.grid.spacing()
        return tokens.HEIGHT_CONTROL

    def event(self, event):
        from PySide6.QtCore import QEvent
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.FontChange) and hasattr(self, 'grid'):
            self.arrange()
        return super().event(event)

    def minimumSizeHint(self):
        return QSize(0, self.heightForWidth(max(1,self.width())))

    def sizeHint(self):
        return self.minimumSizeHint()
