"""Application menus sharing the same operations as buttons and result menus."""
from .shortcut_catalog import key as shortcut_key

from .theme import set_enabled
from document_search import __version__, external, i18n
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu

from document_search.ui.message_dialog import MessageBox, StandardButton
from PySide6.QtCore import QObject



HANDBOOK_URL = 'https://github.com/xHecktor/Document-Search-for-Synology/blob/main/docs/{folder}/README.md'


def handbook_url():
    folder = 'handbuch' if i18n.interface_language() == 'de' else 'manual'
    return HANDBOOK_URL.format(folder=folder)


def open_handbook():
    external.open_url(handbook_url())


class AboutTexts(QObject):
    pass


def about_dialog(parent=None):
    box = MessageBox.about_dialog(
        parent,
        AboutTexts.tr("About Document Search for Synology"),
        #: %1 is the installed application version.
        AboutTexts.tr("Document Search for Synology %1").replace("%1", __version__),
        captions={StandardButton.Ok: AboutTexts.tr("OK")},
    )
    box.setObjectName("aboutDialog")
    return box


def show_about(parent):
    box = about_dialog(parent)
    box.exec()
    box.deleteLater()


def add_action(menu, text, callback, shortcut=None):
    a = menu.addAction(text)
    a.triggered.connect(lambda checked=False: callback())
    if shortcut:
        a.setShortcut(shortcut_key(shortcut))
    return a


def build_file_menu(w, file):
    from .file_menu import populate
    from .main.accounts import AccountControls

    if hasattr(w, '_runtime'):
        w.account_controls = AccountControls(w)

    def file_entries(*args):
        file.clear()
        w.file_actions = populate(w, file)
        file.addSeparator()
        if hasattr(w, 'account_controls'):
            accounts = file.addMenu(AboutTexts.tr("NAS accounts"))
            w.account_controls.populate(accounts)
            accounts.aboutToShow.connect(lambda: w.account_controls.populate(accounts))
        add_action(file, AboutTexts.tr("Downloads …"), lambda: w.transfers.show()).setData("downloads")
        add_action(file, AboutTexts.tr("Cache …"), w.show_download_history).setData("download_cache")
        file.addSeparator()
        add_action(file, AboutTexts.tr("Exit"), w.close, "close")
    file_entries()
    file.aboutToShow.connect(file_entries)
    w.table.selectionModel().selectionChanged.connect(file_entries)


def build_search_menu(w, search):
    add_action(search, AboutTexts.tr("Search"), lambda: w.search_flow_part.enter_search(finish_words=False), 'search')
    cancel = add_action(search, AboutTexts.tr("Cancel search"), w.escape, 'escape')
    def cancel_state():
        set_enabled(cancel,w.cancel_button.isEnabled(),AboutTexts.tr("No cancellable search is running."))
    w.cancel_button.changed.connect(cancel_state)
    cancel_state()
    search.addSeparator()
    add_action(search, AboutTexts.tr("Save current search …"), w.save_current_search, 'save')
    update_saved = add_action(search, AboutTexts.tr("Update loaded search"), w.update_saved_search)
    def saved_state():
        set_enabled(update_saved,w.saved_update_action.isEnabled(),AboutTexts.tr("Load a saved search first."))
    w.saved_update_action.changed.connect(saved_state)
    saved_state()
    add_action(search, AboutTexts.tr("My searches …"), w.manage_saved_searches)
    # Search mode through the menu instead of the (hidden) choice.
    search.addSeparator()
    within = search.addMenu(AboutTexts.tr("Search in"))
    w.search_in_actions = {}
    group = QActionGroup(within)
    for mode, label in (('all', AboutTexts.tr("Name or content")), ('name', AboutTexts.tr("name only")), ('content', AboutTexts.tr("content only"))):
        item = within.addAction(label)
        item.setCheckable(True)
        group.addAction(item)
        item.triggered.connect(lambda _checked=False, mode=mode: w.mode.setCurrentIndex(max(0, w.mode.findData(mode))))
        w.search_in_actions[mode] = item

    def search_in_state(*_):
        current = w.mode.currentData()
        for mode, item in w.search_in_actions.items():
            item.setChecked(mode == current)
    w.mode.currentIndexChanged.connect(search_in_state)
    within.aboutToShow.connect(search_in_state)
    search_in_state()


def build_preview_menu(w, view):
    preview_menu = QMenu(AboutTexts.tr("Preview"), view)
    view.addMenu(preview_menu).setData("preview_options")
    preview_menu.addSection(AboutTexts.tr("Position")).setData("position")
    group = QActionGroup(w)
    for label, value in ((AboutTexts.tr("Right"), "right"), (AboutTexts.tr("Below"), "bottom")):
        a = QAction(label, group)
        preview_menu.addAction(a)
        a.setData(value)
        a.setCheckable(True)
        a.setChecked(value == w.preview_position)
        group.addAction(a)
        a.triggered.connect(lambda checked=False, p=value: w.set_preview_position(p))
        w.preview_position_actions[value] = a
    preview_menu.addSection(AboutTexts.tr("Default zoom")).setData("default_zoom")
    zoom_group=QActionGroup(w)
    for title,value in [(AboutTexts.tr("Whole page"),'page'),(AboutTexts.tr("Page width"),'width'),('100 %','actual')]:
        item=preview_menu.addAction(title);item.setData(value);item.setCheckable(True);zoom_group.addAction(item)
        item.setChecked(w.preview.zoom.currentData()==value)
        item.triggered.connect(lambda checked=False,value=value:w.preview.zoom.setCurrentIndex(w.preview.zoom.findData(value)))
    preview_menu.addSeparator()
    details=preview_menu.addAction(AboutTexts.tr("File information in preview"));details.setCheckable(True)
    details.setData("preview_details")
    details.setChecked(w.preview.details_button.isChecked());details.toggled.connect(w.preview.details_button.setChecked);w.preview.details_button.toggled.connect(details.setChecked)
    preview_menu.addMenu(w.preview.tools.groups_menu)


def build_map_menu(w, view):
    map_menu = view.addMenu(AboutTexts.tr("Map"))
    map_menu.menuAction().setData("map")

    def active_map():
        return getattr(getattr(w, 'tiles', None), 'photo_map', None)

    map_menu.addAction(AboutTexts.tr("Show all"), lambda: active_map().fit()).setData("fit")
    follow = map_menu.addAction(AboutTexts.tr("Follow selection"))
    follow.setData("follow")
    follow.setCheckable(True)
    follow.triggered.connect(lambda enabled: active_map().set_follow(enabled))
    crop = map_menu.addAction(AboutTexts.tr("Visible area only"))
    crop.setData("crop")
    crop.setCheckable(True)
    crop.triggered.connect(lambda enabled: active_map().couple(enabled))
    # Headings and check marks, no submenus.
    map_menu.addSection(AboutTexts.tr("List next to map")).setData("map_list")
    lists = {}
    for label, mode in ((AboutTexts.tr("Details"), 'compact'), (AboutTexts.tr("Tiles"), 'tiles_medium')):
        item = map_menu.addAction(label)
        item.setCheckable(True)
        item.triggered.connect(lambda _, value=mode: active_map().set_list_mode(value))
        item.setData(mode)
        lists[mode] = item
    map_menu.addSection(AboutTexts.tr("Position")).setData("map_position")
    positions = {}
    for label, position in ((AboutTexts.tr("Right of map"), 'right'), (AboutTexts.tr("Below map"), 'bottom'), (AboutTexts.tr("Map only"), 'map')):
        item = map_menu.addAction(label)
        item.setCheckable(True)
        item.triggered.connect(lambda _, value=position: active_map().set_position(value))
        item.setData(position)
        positions[position] = item
    map_menu.addSeparator()
    detach_map = map_menu.addAction(AboutTexts.tr("Detach map"))
    detach_map.setData("detach")
    detach_map.triggered.connect(lambda: active_map().toggle_detached())
    map_menu.addAction(AboutTexts.tr("Map source …"), lambda: active_map().show_tile_settings()).setData("map_source")

    def map_menu_state():
        photo_map = active_map()
        detached = photo_map is not None and photo_map.detached is not None
        active = photo_map is not None and w.tiles.mode == 'map'
        map_menu.setEnabled(active or detached)
        for position, item in positions.items():
            item.setEnabled(active and not detached)
            item.setChecked(photo_map is not None and photo_map.position == position)
        for mode, item in lists.items():
            item.setChecked(photo_map is not None and photo_map.list_mode == mode)
        follow.setChecked(photo_map is None or photo_map.follow)
        crop.setChecked(photo_map is not None and photo_map.only_bounds)
        detach_map.setText(AboutTexts.tr("Dock map") if detached else AboutTexts.tr("Detach map"))

    view.aboutToShow.connect(map_menu_state)
    map_menu.aboutToShow.connect(map_menu_state)
    w.map_menu = map_menu


def build_view_menu(w, view):
    for text, button, key in (
        (AboutTexts.tr("Result filters"), w.filter_button, "filters"),
        (AboutTexts.tr("Document preview"), w.preview_button, "preview"),
    ):
        a = view.addAction(text)
        a.setData(key)
        a.setCheckable(True)
        a.setChecked(button.isChecked())
        a.toggled.connect(button.setChecked)
        button.toggled.connect(a.setChecked)
        if key:
            a.setShortcut(shortcut_key(key))
    view.addSeparator()
    display = QMenu(AboutTexts.tr("Display"), view)
    view.addMenu(display).setData("display")
    group = QActionGroup(w)
    w.result_view_actions = {}
    for label, value in ((AboutTexts.tr("Details"), "compact"), (AboutTexts.tr("Details with snippets"), "snippets"),
                         (AboutTexts.tr("Medium tiles"), "tiles_medium"), (AboutTexts.tr("Large tiles"), "tiles_large"), (AboutTexts.tr("Map"), "map")):
        a = QAction(label, group)
        display.addAction(a)
        a.setCheckable(True)
        group.addAction(a)
        a.triggered.connect(lambda checked=False, v=value: w.set_result_view(v))
        w.result_view_actions[value] = a
    from .sort_menu import SortMenu
    sort_menu = QMenu(AboutTexts.tr("Sort by"), w)
    view.addMenu(sort_menu).setData("sort")
    w.sort_menu = SortMenu(w, sort_menu)
    w.tile_sort_actions = w.sort_menu.columns
    sections = view.addAction(AboutTexts.tr("Group in sections"))
    sections.setData("sections")
    sections.setCheckable(True)
    def sync_sections():
        from PySide6.QtCore import QSignalBlocker
        with QSignalBlocker(sections):
            sections.setChecked(w.drive.sections_enabled)
    view.aboutToShow.connect(sync_sections)
    sections.toggled.connect(lambda checked: w.drive.set_sections_preference(checked))
    folders=view.addAction(AboutTexts.tr("Folders before files"));folders.setCheckable(True);folders.setChecked(w.config.directories_first)
    folders.setData("folders_first")
    def folders_changed(checked):
        from dataclasses import replace
        w.layout_settings.setValue('directories_first',checked);w.config=replace(w.config,directories_first=checked);w.service.config=w.config
    folders.toggled.connect(folders_changed)
    view.addSeparator()
    build_preview_menu(w, view)
    build_map_menu(w, view)
    view.addSeparator()
    add_action(view, AboutTexts.tr("Reset window layout"), w.reset_layout).setData("reset_layout")


def build_help_menu(w, help):
    from .storage_icons import show_storage_legend
    handbook = add_action(help, AboutTexts.tr("Manual"), open_handbook)
    handbook.setData("manual")
    add_action(help, AboutTexts.tr("Setup guide …"), w.open_setup_assistant)
    w.help_action = add_action(help, AboutTexts.tr("Search help"), w.search_help, "help")
    add_action(help, AboutTexts.tr("Keyboard shortcuts"), w.keyboard_help)
    add_action(help,AboutTexts.tr("Explain icons …"),lambda:show_storage_legend(w))
    help.addSeparator()
    from .language_menu import add_language_menu
    w.language_menu = add_language_menu(w, help)
    add_action(help, AboutTexts.tr("Check for updates …"), lambda: w.open_update_dialog())
    def licenses():
        from .license_information import show_license_information
        show_license_information(w,w._runtime.dictionary)
    add_action(help, AboutTexts.tr("License information"), licenses)
    add_action(help, AboutTexts.tr("About …"), lambda: show_about(w)).setObjectName("aboutAction")


def build_menus(w):
    w.application_menu_bar = w.menuBar()
    file = w.application_menu_bar.addMenu(AboutTexts.tr("&File"))
    search = w.application_menu_bar.addMenu(AboutTexts.tr("&Search"))
    view = w.application_menu_bar.addMenu(AboutTexts.tr("&View"))
    tools = w.application_menu_bar.addMenu(AboutTexts.tr("&Tools"))
    help = w.application_menu_bar.addMenu(AboutTexts.tr("&Help"))
    w.application_menus = [file, search, view, tools, help]
    w.application_menu_actions = [menu.menuAction() for menu in w.application_menus]

    build_file_menu(w, file)
    build_search_menu(w, search)
    build_view_menu(w, view)
    from .tool_menu import populate as tools_entries
    from .network_shares_dialog import open_network_shares
    tools_entries(tools,pdf=w.open_pdf_audit,terms=w.manage_related_terms,settings=w.edit_settings,
                  shares=lambda: open_network_shares(w))
    w.main_tools_menu = tools

    build_help_menu(w, help)
    for key, callback in (
        ("search_focus", w.search_input.setFocus),
        ("focus", w.cycle_focus),
        ("detach", w.detach_preview),
    ):
        a = QAction(w)
        a.setShortcut(shortcut_key(key))
        a.triggered.connect(lambda checked=False, c=callback: c())
        w.addAction(a)
        w.shortcuts.append(a)
