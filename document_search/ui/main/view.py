"""Construction of result widgets with fixed data and Qt callback inputs."""
from ..kit import Button, ProgressBar
from ..kit import Table, EmptyState, ButtonRow
from PySide6.QtCore import Qt,QSize, QObject
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QStyle, QLabel, QHBoxLayout, QWidget, QSizePolicy



class ViewTexts(QObject):
    pass


def clearable_sort(header):
    """Auftrag 44 K2 (09.12.): erster Klick aufsteigend, zweiter absteigend, dritter Klick auf
    denselben Kopf hebt die Sortierung auf; Spalte -1 ist die Reihenfolge der NAS (Relevanz).
    Nach jedem ``restoreState`` des Kopfs erneut aufrufen."""
    header.setSortIndicatorClearable(True)


def result_table(parent,model,proxy,layout_settings,column_menu, *, measure_loading=False):
    saved_widths=any(layout_settings.contains(key) for key in ('tables/results','column_widths','columns'))
    initial_widths = (260, 75, 180, 110, 145, 65, 100, 120)
    # The default columns need no data scan when the results view reappears.
    # Runde A: im Testlauf misst die Ansicht ihre Zeichenzeit selbst (``paintEvent``).
    from ..result_paint_metrics import measured_view
    table = measured_view(Table, loading=measure_loading)(fill=0, align={3: 'right'}, key='results', settings=layout_settings, fill_min=240,
                  caps={model.columnCount() - 1: 140}, widths={i: initial_widths[i] for i in (1, 2, 3, 4)})
    # Keep the declared minimum when a scrollbar changes the viewport width.
    table.column_layout().fill_base = 240
    table.setProperty('ownHeaderMenu', True)
    table.setProperty('fillColumn', 0)
    table._kit_columns.busy=True
    table.setModel(proxy)
    table.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Ignored)
    icon_side = max(16,table.fontMetrics().height())
    table.setIconSize(QSize(16,16))
    table.setSortingEnabled(True)
    clearable_sort(table.horizontalHeader())
    table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    for column, width in enumerate(initial_widths):
        table.setColumnWidth(column, width)
    table.horizontalHeader().setMinimumSectionSize(65)
    table.horizontalHeader().setStretchLastSection(False)
    table.horizontalHeader().setTextElideMode(Qt.TextElideMode.ElideRight)
    table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header = table.horizontalHeader()
    header.setSectionsMovable(True)
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
    for position, logical in enumerate((0, 1, 4, 3, 2, 5, 6, 7)):
        header.moveSection(header.visualIndex(logical), position)
    for column in range(1,model.columnCount()):
        table.setColumnHidden(column,column not in (1,2,3,4))
    header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    # Keep the existing visibility/reset menu as the single header menu.
    header.customContextMenuRequested.disconnect(table._kit_columns._menu)
    header.customContextMenuRequested.connect(column_menu)
    columns = layout_settings.value("columns")
    if columns:
        table.horizontalHeader().restoreState(columns)
        # Qt makes sections added after a saved header visible on restore.
        # 0.17.1 had 11 columns; offer new metadata only when selected.
        visible = set()
        if layout_settings.contains("visible_columns"):
            for value in layout_settings.value("visible_columns", [], type=list):
                try:
                    visible.add(int(value))
                except (TypeError, ValueError):
                    pass
        else:
            visible = {i for i in range(min(11, model.columnCount()))
                       if not table.isColumnHidden(i)}
        for column in range(model.columnCount()):
            table.setColumnHidden(column, column != 0 and column not in visible)
        # Befund K2 (Windows, 0620/2): restoreState übernimmt das Flag aus dem gespeicherten Zustand;
        # ein Zustand aus einer älteren Version schaltet die aufhebbare Sortierung sonst wieder ab.
        clearable_sort(table.horizontalHeader())
    if not columns:
        metrics = header.fontMetrics()
        arrow = parent.style().pixelMetric(QStyle.PixelMetric.PM_HeaderMarkSize)
        margin = parent.style().pixelMetric(QStyle.PixelMetric.PM_HeaderMargin)
        for column, caption in enumerate(model.headers()):
            table.setColumnWidth(column, max(table.columnWidth(column), metrics.horizontalAdvance(caption) + arrow + 2 * margin + metrics.horizontalAdvance(" ")))
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    table._kit_columns.busy=False;table._kit_columns.user_sized=saved_widths
    from ..result_columns import ResultColumns
    result_columns=ResultColumns(table,layout_settings)
    table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    return table,result_columns


def start_panel(table,fill_example):
    buttons={};row=ButtonRow()
    for key,label in (('word',ViewTexts.tr("Search for a word")),('pdf2024',ViewTexts.tr("Only PDFs from 2024")),('camera',ViewTexts.tr("Photos from a camera"))):
        button=Button(label);button.clicked.connect(lambda checked=False,key=key:fill_example(key));row.add(button);buttons[key]=button
    panel=EmptyState(ViewTexts.tr("No search yet"),ViewTexts.tr("Enter a search term and press “Search”. Examples only fill in the fields."),table.viewport(),action=row)
    return panel,buttons


def status_footer(parent,compact):
    from ..theme import set_margins,set_spacing,set_enabled
    bottom = QHBoxLayout()
    set_margins(bottom, 'flat')
    set_spacing(bottom, compact=False)
    total = QLabel(ViewTexts.tr("0 results"), parent)
    total.setTextFormat(Qt.TextFormat.PlainText)
    from ..results_status import SearchResultsStatus

    progress = ProgressBar()
    progress.setMinimumWidth(60)
    progress.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    progress.setTextVisible(False)
    progress.setMaximumWidth(160 if compact else 250)
    progress.hide()
    progress.setRange(0, 100)
    progress.setValue(0)
    # Abnahme L (Entwurf laden-speicher-0530 A, B, D): rechts der Zustand („Ladeschritt fertig“,
    # „Laden angehalten“, „unvollständig: …“), dann „Nächste N“ und „Alle laden“. Der Text kürzt sich
    # vor den Knöpfen (Punkt 9), gedämpft wie die übrigen Zustände (N Punkt 2).
    from ..kit import ElidedLabel
    load_state = ElidedLabel('', tone='muted')
    load_state.setObjectName('loadState')
    load_state.setAccessibleName(ViewTexts.tr("Loading status"))
    load_state.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    load_state.hide()
    next_button = Button(ViewTexts.tr("Next 1,000"))
    next_button.setToolTip(ViewTexts.tr("Load the next batch"))
    next_button.hide()
    more_button = Button(ViewTexts.tr("Load all"))
    more_button.setToolTip(ViewTexts.tr("Load all remaining results"))
    # Runde N2: kein reservierter Platz mehr (aus Q-b2); seit L erscheint der Knopf nur am Ende eines
    # Ladeschritts, ausgeblendet ließ er eine Lücke vor „Downloads“.
    set_enabled(more_button, False, ViewTexts.tr("More results can be loaded once the current request finishes, if another page is available."))
    more_button.hide()
    # Auftrag 44 Runde 2 (1): Zählung, Zustandstext, Ladebalken, „Details“, „Nächste …“, „Alle laden“;
    # verborgen hält nichts Platz, „Details“ rückt nur mit den Ladeknöpfen.
    result_status = SearchResultsStatus(total, parent, progress=progress, state=load_state,
                                        buttons=(next_button, more_button))
    bottom.addWidget(result_status, 1)
    bottom_widget = QWidget()
    bottom_widget.setLayout(bottom)
    status_bottom = bottom_widget
    return total,result_status,progress,load_state,next_button,more_button,status_bottom
