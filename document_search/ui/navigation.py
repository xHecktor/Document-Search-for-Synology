from .shortcut_catalog import key as shortcut_key
"""Application menus sharing the same operations as buttons and result menus."""

from .theme import set_enabled
from document_search import __version__, external
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu

from document_search.ui.message_dialog import MessageBox, StandardButton
from PySide6.QtCore import QObject, QPoint



HANDBOOK_URL = 'https://github.com/xHecktor/Document-Search-for-Synology/blob/main/docs/handbuch/README.md'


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


def build_menus(w):
    w.application_menu_bar = w.menuBar()
    file = w.application_menu_bar.addMenu("&Datei")
    search = w.application_menu_bar.addMenu("&Suche")
    view = w.application_menu_bar.addMenu("&Ansicht")
    tools = w.application_menu_bar.addMenu("&Werkzeuge")
    help = w.application_menu_bar.addMenu("&Hilfe")
    w.application_menus = [file, search, view, tools, help]
    w.application_menu_actions = [menu.menuAction() for menu in w.application_menus]

    def action(menu, text, callback, shortcut=None):
        a = menu.addAction(text)
        a.triggered.connect(lambda checked=False: callback())
        if shortcut:
            a.setShortcut(shortcut_key(shortcut))
        return a

    from .file_menu import populate
    from .main.accounts import AccountControls

    if hasattr(w, '_runtime'):
        w.account_controls = AccountControls(w)

    def file_entries(*args):
        file.clear()
        w.file_actions = populate(w, file)
        file.addSeparator()
        if hasattr(w, 'account_controls'):
            accounts = file.addMenu('NAS-Konten')
            w.account_controls.populate(accounts)
            accounts.aboutToShow.connect(lambda: w.account_controls.populate(accounts))
        action(file, "Downloads …", lambda: w.transfers.show())
        action(file, "Zwischenspeicher …", w.show_download_history)
        file.addSeparator()
        action(file, "Beenden", w.close, "close")
    file_entries()
    file.aboutToShow.connect(file_entries)
    w.table.selectionModel().selectionChanged.connect(file_entries)
    action(search, 'Suchen', lambda: w.search_flow_part.enter_search(finish_words=False), 'search')
    cancel = action(search, 'Suche abbrechen', w.escape, 'escape')
    def cancel_state():
        set_enabled(cancel,w.cancel_button.isEnabled(),'Es läuft keine abbrechbare Suche.')
    w.cancel_button.changed.connect(cancel_state)
    cancel_state()
    search.addSeparator()
    action(search, 'Aktuelle Suche speichern …', w.save_current_search, 'save')
    update_saved = action(search, 'Geladene Suche aktualisieren', w.update_saved_search)
    def saved_state():
        set_enabled(update_saved,w.saved_update_action.isEnabled(),'Zuerst eine gespeicherte Suche laden.')
    w.saved_update_action.changed.connect(saved_state)
    saved_state()
    action(search, 'Meine Suchen …', w.manage_saved_searches)
    # Teil R7 (Entwurf 0452c): Suchart über das Menü statt über die (ausgeblendete) Auswahl.
    search.addSeparator()
    within = search.addMenu('Suchen in')
    w.search_in_actions = {}
    from PySide6.QtGui import QActionGroup
    group = QActionGroup(within)
    for mode, label in (('all', 'Name oder Inhalt'), ('name', 'nur Name'), ('content', 'nur Inhalt')):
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

    for text, button, key in (
        ("Trefferfilter", w.filter_button, "filters"),
        ("Dokumentvorschau", w.preview_button, "preview"),
    ):
        a = view.addAction(text)
        a.setCheckable(True)
        a.setChecked(button.isChecked())
        a.toggled.connect(button.setChecked)
        button.toggled.connect(a.setChecked)
        if key:
            a.setShortcut(shortcut_key(key))
    view.addSeparator()
    display = view.addMenu("Darstellung")
    group = QActionGroup(w)
    w.result_view_actions = {}
    for label, value in (("Details", "compact"), ("Details mit Fundstellen", "snippets"),
                         ("Kacheln mittel", "tiles_medium"), ("Kacheln groß", "tiles_large"), ("Karte", "map")):
        a = QAction(label, group)
        display.addAction(a)
        a.setCheckable(True)
        group.addAction(a)
        a.triggered.connect(lambda checked=False, v=value: w.set_result_view(v))
        w.result_view_actions[value] = a
    from .storage_icons import show_storage_legend
    from .sort_menu import SortMenu
    sort_menu = QMenu('Sortieren nach', w)
    view.addMenu(sort_menu)
    w.sort_menu = SortMenu(w, sort_menu)
    w.tile_sort_actions = w.sort_menu.columns
    sections = view.addAction('In Abschnitte gliedern')
    sections.setCheckable(True)
    def sync_sections():
        from PySide6.QtCore import QSignalBlocker
        with QSignalBlocker(sections):
            sections.setChecked(w.drive.sections_enabled)
    view.aboutToShow.connect(sync_sections)
    sections.toggled.connect(lambda checked: w.drive.set_sections_preference(checked))
    folders=view.addAction('Ordner vor Dateien');folders.setCheckable(True);folders.setChecked(w.config.directories_first)
    def folders_changed(checked):
        from dataclasses import replace
        w.layout_settings.setValue('directories_first',checked);w.config=replace(w.config,directories_first=checked);w.service.config=w.config
    folders.toggled.connect(folders_changed)
    view.addSeparator()
    preview_menu = view.addMenu("Vorschau")
    preview_menu.addSection("Position")
    group = QActionGroup(w)
    for label, value in (("Rechts", "right"), ("Unten", "bottom")):
        a = QAction(label, group)
        preview_menu.addAction(a)
        a.setCheckable(True)
        a.setChecked(value == w.preview_position)
        group.addAction(a)
        a.triggered.connect(lambda checked=False, p=value: w.set_preview_position(p))
        w.preview_position_actions[value] = a
    preview_menu.addSection('Standard-Zoom')
    zoom_group=QActionGroup(w)
    for title,value in [('Ganze Seite','page'),('Seitenbreite','width'),('100 %','actual')]:
        item=preview_menu.addAction(title);item.setCheckable(True);zoom_group.addAction(item)
        item.setChecked(w.preview.zoom.currentData()==value)
        item.triggered.connect(lambda checked=False,value=value:w.preview.zoom.setCurrentIndex(w.preview.zoom.findData(value)))
    preview_menu.addSeparator()
    details=preview_menu.addAction('Dateiinformationen in der Vorschau');details.setCheckable(True)
    details.setChecked(w.preview.details_button.isChecked());details.toggled.connect(w.preview.details_button.setChecked);w.preview.details_button.toggled.connect(details.setChecked)
    preview_menu.addMenu(w.preview.tools.groups_menu)
    map_menu = view.addMenu('Karte')

    def active_map():
        return getattr(getattr(w, 'tiles', None), 'photo_map', None)

    map_menu.addAction('Alle zeigen', lambda: active_map().fit())
    follow = map_menu.addAction('Folgt Auswahl')
    follow.setCheckable(True)
    follow.triggered.connect(lambda enabled: active_map().set_follow(enabled))
    crop = map_menu.addAction('Nur Ausschnitt')
    crop.setCheckable(True)
    crop.triggered.connect(lambda enabled: active_map().couple(enabled))
    # Entwurf kartenkopf-0447 Fall C (Teil L10): Überschriften, Häkchen, keine Untermenüs.
    map_menu.addSection('Liste neben der Karte')
    lists = {}
    for label, mode in (('Details', 'compact'), ('Kacheln', 'tiles_medium')):
        item = map_menu.addAction(label)
        item.setCheckable(True)
        item.triggered.connect(lambda _, value=mode: active_map().set_list_mode(value))
        lists[mode] = item
    map_menu.addSection('Position')
    positions = {}
    for label, position in (('Rechts von der Karte', 'right'), ('Unter der Karte', 'bottom'), ('Nur Karte', 'map')):
        item = map_menu.addAction(label)
        item.setCheckable(True)
        item.triggered.connect(lambda _, value=position: active_map().set_position(value))
        positions[position] = item
    map_menu.addSeparator()
    detach_map = map_menu.addAction('Karte auskoppeln')
    detach_map.triggered.connect(lambda: active_map().toggle_detached())
    map_menu.addAction('Kartenquelle …', lambda: active_map().show_tile_settings())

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
        detach_map.setText('Karte einbetten' if detached else 'Karte auskoppeln')

    view.aboutToShow.connect(map_menu_state)
    map_menu.aboutToShow.connect(map_menu_state)
    w.map_menu = map_menu
    view.addSeparator()
    action(view, "Fensterlayout zurücksetzen", w.reset_layout)

    from .tool_menu import populate as tools_entries
    from .network_shares_dialog import open_network_shares
    tools_entries(tools,pdf=w.open_pdf_audit,terms=w.manage_related_terms,settings=w.edit_settings,
                  shares=lambda: open_network_shares(w))
    w.main_tools_menu = tools

    handbook = action(help, 'Handbuch', lambda: external.open_url(HANDBOOK_URL))
    handbook.setData(HANDBOOK_URL)
    action(help, 'Einrichtungshilfe …', w.open_setup_assistant)
    w.help_action = action(help, "Suchhilfe", w.search_help, "help")
    action(help, "Tastenkürzel", w.keyboard_help)
    action(help,"Symbole erklären …",lambda:show_storage_legend(w))
    help.addSeparator()
    action(help, "Nach Updates suchen …", lambda: w.open_update_dialog())
    def licenses():
        from .license_information import show_license_information
        show_license_information(w,w._runtime.dictionary)
    action(help, "Lizenzinformationen", licenses)
    action(help, AboutTexts.tr("About …"), lambda: show_about(w)).setObjectName("aboutAction")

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
