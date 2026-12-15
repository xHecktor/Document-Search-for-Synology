"""Acceptance measurements for the shared preview, menus and OCR controls."""
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QLabel


def preview_head(pane):
    symbols = 0
    for label in pane.pane_header.findChildren(QLabel):
        pixmap = label.pixmap()
        symbols += label.isVisibleTo(pane) and pixmap is not None and not pixmap.isNull()
    return dict(hoehe=pane.pane_header.height(), symbole=symbols,
                text_links=pane.title.mapTo(pane, QPoint()).x(),
                werkzeugleiste_links=pane.toolbar.mapTo(pane, QPoint()).x())


def compare_preview_heads(main, audit):
    if main['symbole'] != 1 or audit['symbole'] != 1 or any(
            abs(main[key] - audit[key]) > 1 for key in ('hoehe', 'text_links', 'werkzeugleiste_links')):
        raise AssertionError('Die Vorschauköpfe weichen voneinander ab.')


def view_entries(menu, level=1, *, structural=False):
    result = []
    for action in menu.actions():
        child = action.menu()
        kind = 'menue' if child else ('abschnitt' if action.text() else 'trenner') if action.isSeparator() else 'aktion'
        toolbar = child is not None and child.objectName() == 'previewToolbarMenu'
        text = child.objectName() if toolbar and structural else action.text()
        result.append(dict(ebene=level, text=text, art=kind, checkbar=action.isCheckable(),
                           angehakt=action.isChecked()))
        if child and not toolbar:
            result.extend(view_entries(child, level + 1, structural=structural))
    return result


def check_view_menu(menu, *, audit=False):
    if audit:
        actions = menu.actions()
        if (len(actions) != 3 or not actions[0].isCheckable() or not actions[1].isSeparator()
                or actions[2].menu() is None or actions[2].menu().objectName() != "previewToolbarMenu"):
            raise AssertionError('Das Menü Ansicht hat eine andere Gliederung.')
        return view_entries(menu)

    def structure(menu):
        return [(action.menu().objectName() or action.data() if action.menu() else action.data(),
                 "menu" if action.menu() else "section" if action.isSeparator() and action.data()
                 else "separator" if action.isSeparator() else "action")
                for action in menu.actions()]

    expected = [
        ("filters", "action"), ("preview", "action"), (None, "separator"),
        ("display", "menu"), ("sort", "menu"), ("sections", "action"), ("folders_first", "action"),
        (None, "separator"), ("preview_options", "menu"), ("map", "menu"), (None, "separator"),
        ("reset_layout", "action"),
    ]
    if structure(menu) != expected:
        raise AssertionError('Das Menü Ansicht hat eine andere Gliederung.')
    entries = {action.data(): action for action in menu.actions() if action.data()}
    preview = entries["preview_options"].menu()
    expected_preview = [
        ("position", "section"), ("right", "action"), ("bottom", "action"), ("default_zoom", "section"),
        ("page", "action"), ("width", "action"), ("actual", "action"), (None, "separator"),
        ("preview_details", "action"), ("previewToolbarMenu", "menu"),
    ]
    if structure(preview) != expected_preview:
        raise AssertionError('Das Untermenü Vorschau hat eine andere Gliederung.')
    map_menu = entries["map"].menu()
    if [action.data() for action in map_menu.actions()] != [
        "fit", "follow", "crop", "map_list", "compact", "tiles_medium",
        "map_position", "right", "bottom", "map", None, "detach", "map_source",
    ]:
        raise AssertionError('Das Untermenü Karte hat eine andere Gliederung.')
    checkable = {"filters", "preview", "sections", "folders_first", "preview_details", "follow", "crop"}
    if any(not entry.isCheckable() for surface in (menu, preview, map_menu) for entry in surface.actions()
           if entry.data() in checkable):
        raise AssertionError('Im Menü Ansicht fehlt ein Häkchen.')
    return view_entries(menu)


def placement_form_data(placement):
    from PySide6.QtWidgets import QFrame
    from .ui.kit import Button, Form
    from .ui.ocr_placement import PlacementTexts

    options = {
        mode: dict(formular_vorhanden=detail.findChild(Form) is not None,
                   offen=not detail.isHidden(), trennlinien=sum(
                       bool(line.property('formDivider')) for line in detail.findChildren(QFrame)))
        for mode, detail in placement.forms.items()
    }
    form = placement.forms['folder'].findChild(Form)
    folder = form.row_of(placement.folder)
    preserve = form.row_of(placement.preserve)
    return dict(optionen=options, aktiv=placement.choices.value(),
                ordneraktion_gleiche_zeile=folder is not None and isinstance(folder.action, Button)
                and folder.action.text() == PlacementTexts.tr("Choose folder …"),
                ordnerstruktur_eigene_zeile=preserve is not None and preserve is not folder
                and preserve.field is placement.preserve)


def check_placement_form(values):
    if not all(option['formular_vorhanden'] and option['trennlinien'] == 0
               and option['offen'] == (mode == values['aktiv'])
               for mode, option in values['optionen'].items()):
        raise AssertionError('Jede aufgeklappte Ablageoption muss ein Formular ohne Trennlinien zeigen.')
    if not values['ordneraktion_gleiche_zeile'] or not values['ordnerstruktur_eigene_zeile']:
        raise AssertionError('Ordneraktion und Ordnerstruktur stehen in den falschen Formularzeilen.')


def mark_header_data(header):
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtWidgets import QStyleOptionHeader
    from .testlauf_widgets import rect_data
    from .ui.pdf_audit_marks import MARK_COLUMN
    from .ui.pdf_audit_model import AuditModelTexts

    option = QStyleOptionHeader()
    header.initStyleOptionForIndex(option, MARK_COLUMN)
    viewport = header.viewport().rect()
    section = QRect(header.sectionViewportPosition(MARK_COLUMN), 0,
                    header.sectionSize(MARK_COLUMN), viewport.height())
    indicator = header.indicator_rect(section)
    tooltip = header.model().headerData(MARK_COLUMN, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole)
    # Compared with the translated column name of the model, not with German text.
    return dict(text=option.text, tooltip=tooltip, accessible_name=header.accessibleName(),
                spaltenname=AuditModelTexts.tr("Mark"),
                spaltenbreite=section.width(), sollbreite=header.mark_width(), kaestchen=rect_data(indicator),
                gekuerzt=not (header.isVisible() and indicator.isValid() and section.contains(indicator)
                              and viewport.contains(indicator)))


def check_mark_header(values):
    if (values['text'] or values['gekuerzt'] or values['spaltenbreite'] != values['sollbreite']
            or not values.get('spaltenname') or values['tooltip'] != values['spaltenname']
            or values['accessible_name'] != values['spaltenname']):
        raise AssertionError('Der Markierungskopf benötigt ein vollständiges Kästchen ohne Text und den Namen der Markierungsspalte.')
