from ..kit import Section, tokens
from ..kit import Button
from ..shortcut_catalog import key as shortcut_key
"""Search widget construction with explicit configuration and callback inputs."""
from dataclasses import dataclass
from typing import Any,Callable
from PySide6.QtCore import Qt, QObject
from PySide6.QtGui import QShortcut,QKeySequence,QAction
from PySide6.QtWidgets import QMenu
from ..nas_filters import NasFilterState
from ..theme import set_enabled,set_spacing,set_margins



class QueryViewTexts(QObject):
    pass


@dataclass(frozen=True)
class QueryActions:
    add_filter: Callable
    apply_correction: Callable
    edit_all_filters: Callable
    edit_chip: Callable
    expand_search: Callable
    fill_saved_menu: Callable
    focus_storage: Callable
    group_chips: Callable
    manage_saved_searches: Callable
    remove_chip: Callable
    save_current_search: Callable
    search_help: Callable
    prepare_query: Callable
    update_saved_search: Callable


@dataclass
class QueryWidgets:
    all_filters_button: Any = None
    cancel_button: Any = None
    chip_bar: Any = None
    expand_check: Any = None
    few_notice: Any = None
    filter_row_label: Any = None
    mode: Any = None
    nas_filters: Any = None
    refine_button: Any = None
    saved_button: Any = None
    saved_load_menu: Any = None
    saved_menu: Any = None
    saved_update_action: Any = None
    search_area: Any = None
    search_bar: Any = None
    search_button: Any = None
    search_input: Any = None
    slow_query_notice: Any = None


def query_widgets(parent,config,layout_settings,actions):
    view=QueryWidgets()
    from ..search_bar import SearchBar
    view.search_bar = SearchBar(config, window_width=parent.width(), parent=parent)
    for name in ('search_input', 'mode', 'search_button', 'cancel_button', 'expand_check'):
        setattr(view, name, getattr(view.search_bar, name))
    view.mode.setCurrentIndex(max(0,view.mode.findData(layout_settings.value('search/mode',config.default_mode))))
    view.mode.currentIndexChanged.connect(lambda *_:layout_settings.setValue('search/mode',view.mode.currentData()))
    view.slow_query_notice = view.search_bar.notice
    view.search_area = Section('')
    view.search_area.setObjectName('searchArea')
    view.search_area.layout().setContentsMargins(*([tokens.SPACE_XL] * 4))
    search_layout = view.search_area.content
    set_spacing(search_layout, compact=False)
    set_margins(search_layout, 'flat')
    search_layout.addWidget(view.search_bar)
    view.search_bar.timer.timeout.connect(actions.prepare_query)
    view.search_bar.help_requested.connect(actions.search_help)
    view.search_bar.correction_requested.connect(actions.apply_correction)
    view.nas_filters = NasFilterState(parent)
    from ..chip_bar import ChipBar
    view.chip_bar = ChipBar(parent, settings=layout_settings)
    view.filter_row_label = view.chip_bar.title;view.chip_bar.title.hide()
    view.refine_button = view.chip_bar.add_button
    view.chip_bar.field_requested.connect(actions.add_filter)
    view.chip_bar.field_menu.storage_requested.connect(actions.focus_storage)
    view.chip_bar.all_requested.connect(actions.edit_all_filters)
    view.chip_bar.edit_requested.connect(actions.edit_chip)
    view.chip_bar.remove_requested.connect(actions.remove_chip)
    view.chip_bar.group_requested.connect(actions.group_chips)
    view.chip_bar.ungroup_requested.connect(view.nas_filters.ungroup)
    filter_row = view.chip_bar.trailing
    from ..kit import MenuButton
    view.saved_button = MenuButton(QueryViewTexts.tr("My searches"))
    view.saved_button.setMaximumWidth(parent.fontMetrics().horizontalAdvance(QueryViewTexts.tr("My searches with a long name")) + parent.fontMetrics().height() * 2)
    view.saved_button.setToolTip(QueryViewTexts.tr("Manage saved searches and search history"))
    view.saved_button.setAccessibleName(QueryViewTexts.tr("My searches"))
    view.saved_menu = QMenu(view.saved_button)
    view.saved_update_action=QAction(QueryViewTexts.tr("Update loaded search …"),parent)
    view.saved_update_action.triggered.connect(actions.update_saved_search)
    set_enabled(view.saved_update_action, False, QueryViewTexts.tr("Load a saved search first."))
    view.saved_load_menu=view.saved_menu
    view.saved_load_menu.aboutToShow.connect(actions.fill_saved_menu)
    view.saved_button.setMenu(view.saved_menu)
    view.search_bar.add_saved_button(view.saved_button,filter_row)
    search_layout.addWidget(view.chip_bar)
    search_layout.addWidget(view.search_bar.spelling_notice)
    search_layout.addWidget(view.search_bar.notice)
    view.all_filters_button = Button()
    view.all_filters_button.setText(QueryViewTexts.tr("Edit all …"))
    view.all_filters_button.setToolTip(QueryViewTexts.tr("All search filters in one list, with and / or"))
    view.all_filters_button.clicked.connect(actions.edit_all_filters)
    filter_row.addWidget(view.all_filters_button)
    filter_row.addWidget(view.search_bar.interpretation)
    view.search_bar.compact_hide=(view.all_filters_button,)
    view.search_bar.sync_control_sizes()
    add_shortcut = QShortcut(QKeySequence(shortcut_key('add_filter')), parent)
    add_shortcut.activated.connect(view.chip_bar.open_picker)
    view.few_notice = view.search_bar.few_notice
    view.few_notice.clicked.connect(actions.expand_search)
    return view
