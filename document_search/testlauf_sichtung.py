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
    entries = view_entries(menu, structural=True)
    expected = [('Vorschau', 'aktion'), ('', 'trenner'), ('previewToolbarMenu', 'menue')] if audit else [
        ('Trefferfilter', 'aktion'), ('Dokumentvorschau', 'aktion'), ('', 'trenner'),
        ('Darstellung', 'menue'), ('Sortieren nach', 'menue'), ('In Abschnitte gliedern', 'aktion'),
        ('Ordner vor Dateien', 'aktion'), ('', 'trenner'), ('Vorschau', 'menue'), ('Karte', 'menue'), ('', 'trenner'),
        ('Fensterlayout zurücksetzen', 'aktion')]
    if [(entry['text'], entry['art']) for entry in entries if entry['ebene'] == 1] != expected:
        raise AssertionError('Das Menü Ansicht hat eine andere Gliederung.')
    if not audit:
        actions = menu.actions()
        preview_action = next(action for action in actions if action.text() == 'Vorschau')
        preview = preview_action.menu()
        expected_preview = [('Position', 'abschnitt'), ('Rechts', 'aktion'), ('Unten', 'aktion'),
                            ('Standard-Zoom', 'abschnitt'), ('Ganze Seite', 'aktion'),
                            ('Seitenbreite', 'aktion'), ('100 %', 'aktion'), ('', 'trenner'),
                            ('Dateiinformationen in der Vorschau', 'aktion'), ('previewToolbarMenu', 'menue')]
        if [(entry['text'], entry['art']) for entry in view_entries(preview, structural=True)] != expected_preview:
            raise AssertionError('Das Untermenü Vorschau hat eine andere Gliederung.')
        map_menu = next(action.menu() for action in actions if action.text() == 'Karte')
        map_entries = [(entry['text'], entry['art']) for entry in view_entries(map_menu)]
        expected_map = [('Alle zeigen', 'aktion'), ('Folgt Auswahl', 'aktion'),
                        ('Nur Ausschnitt', 'aktion'), ('Liste neben der Karte', 'abschnitt'),
                        ('Details', 'aktion'), ('Kacheln', 'aktion'),
                        ('Position', 'abschnitt'), ('Rechts von der Karte', 'aktion'), ('Unter der Karte', 'aktion'),
                        ('Nur Karte', 'aktion'), ('', 'trenner')]
        if (map_entries[:-2] != expected_map
                or map_entries[-2] not in {('Karte auskoppeln', 'aktion'), ('Karte einbetten', 'aktion')}
                or map_entries[-1] != ('Kartenquelle …', 'aktion')):
            raise AssertionError('Das Untermenü Karte hat eine andere Gliederung.')
    checkable = {'Vorschau'} if audit else {'Trefferfilter', 'Dokumentvorschau', 'In Abschnitte gliedern',
                                           'Ordner vor Dateien', 'Dateiinformationen in der Vorschau', 'Folgt Auswahl', 'Nur Ausschnitt'}
    if any(not entry['checkbar'] for entry in entries if entry['text'] in checkable):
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

    option = QStyleOptionHeader()
    header.initStyleOptionForIndex(option, MARK_COLUMN)
    viewport = header.viewport().rect()
    section = QRect(header.sectionViewportPosition(MARK_COLUMN), 0,
                    header.sectionSize(MARK_COLUMN), viewport.height())
    indicator = header.indicator_rect(section)
    tooltip = header.model().headerData(MARK_COLUMN, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole)
    return dict(text=option.text, tooltip=tooltip, accessible_name=header.accessibleName(),
                spaltenbreite=section.width(), sollbreite=header.mark_width(), kaestchen=rect_data(indicator),
                gekuerzt=not (header.isVisible() and indicator.isValid() and section.contains(indicator)
                              and viewport.contains(indicator)))


def check_mark_header(values):
    if (values['text'] or values['gekuerzt'] or values['spaltenbreite'] != values['sollbreite']
            or values['tooltip'] != 'Markierung' or values['accessible_name'] != 'Markierung'):
        raise AssertionError('Der Markierungskopf benötigt ein vollständiges Kästchen ohne Text und den Namen „Markierung“.')
