"""Acceptance measurements for the shared preview, menus and OCR controls."""
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QLabel


def preview_head(pane):
    symbols = 0
    for label in pane.pane_header.findChildren(QLabel):
        pixmap = label.pixmap()
        symbols += label.isVisibleTo(pane) and pixmap is not None and not pixmap.isNull()
    return dict(height=pane.pane_header.height(), symbols=symbols,
                text_links=pane.title.mapTo(pane, QPoint()).x(),
                toolbar_left=pane.toolbar.mapTo(pane, QPoint()).x())


def compare_preview_heads(main, audit):
    if main['symbols'] != 1 or audit['symbols'] != 1 or any(
            abs(main[key] - audit[key]) > 1 for key in ('height', 'text_links', 'toolbar_left')):
        raise AssertionError('The preview headers differ from each other.')


def view_entries(menu, level=1, *, structural=False):
    result = []
    for action in menu.actions():
        child = action.menu()
        kind = 'menu' if child else ('section' if action.text() else 'divider') if action.isSeparator() else 'action'
        toolbar = child is not None and child.objectName() == 'previewToolbarMenu'
        text = child.objectName() if toolbar and structural else action.text()
        result.append(dict(level=level, text=text, kind=kind, checkbar=action.isCheckable(),
                           ticked=action.isChecked()))
        if child and not toolbar:
            result.extend(view_entries(child, level + 1, structural=structural))
    return result


def check_view_menu(menu, *, audit=False):
    if audit:
        actions = menu.actions()
        if (len(actions) != 3 or not actions[0].isCheckable() or not actions[1].isSeparator()
                or actions[2].menu() is None or actions[2].menu().objectName() != "previewToolbarMenu"):
            raise AssertionError('The menu View has another structure.')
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
        raise AssertionError('The menu View has another structure.')
    entries = {action.data(): action for action in menu.actions() if action.data()}
    preview = entries["preview_options"].menu()
    expected_preview = [
        ("position", "section"), ("right", "action"), ("bottom", "action"), ("default_zoom", "section"),
        ("page", "action"), ("width", "action"), ("actual", "action"), (None, "separator"),
        ("preview_details", "action"), ("previewToolbarMenu", "menu"),
    ]
    if structure(preview) != expected_preview:
        raise AssertionError('The submenu Preview has another structure.')
    map_menu = entries["map"].menu()
    if [action.data() for action in map_menu.actions()] != [
        "fit", "follow", "crop", "map_list", "compact", "tiles_medium",
        "map_position", "right", "bottom", "map", None, "detach", "map_source",
    ]:
        raise AssertionError('The submenu Map has another structure.')
    checkable = {"filters", "preview", "sections", "folders_first", "preview_details", "follow", "crop"}
    if any(not entry.isCheckable() for surface in (menu, preview, map_menu) for entry in surface.actions()
           if entry.data() in checkable):
        raise AssertionError('A checkmark is missing in the menu View.')
    return view_entries(menu)


def placement_form_data(placement):
    from PySide6.QtWidgets import QFrame
    from .ui.kit import Button, Form
    from .ui.ocr_placement import PlacementTexts

    options = {
        mode: dict(form_present=detail.findChild(Form) is not None,
                   is_open=not detail.isHidden(), divider_lines=sum(
                       bool(line.property('formDivider')) for line in detail.findChildren(QFrame)))
        for mode, detail in placement.forms.items()
    }
    form = placement.forms['folder'].findChild(Form)
    folder = form.row_of(placement.folder)
    preserve = form.row_of(placement.preserve)
    return dict(options=options, active=placement.choices.value(),
                folder_action_same_line=folder is not None and isinstance(folder.action, Button)
                and folder.action.text() == PlacementTexts.tr("Choose folder …"),
                folder_structure_own_line=preserve is not None and preserve is not folder
                and preserve.field is placement.preserve)


def check_placement_form(values):
    if not all(option['form_present'] and option['divider_lines'] == 0
               and option['is_open'] == (mode == values['active'])
               for mode, option in values['options'].items()):
        raise AssertionError('Every expanded filing option must show a form without separator lines.')
    if not values['folder_action_same_line'] or not values['folder_structure_own_line']:
        raise AssertionError('Folder action and folder structure are in the wrong form rows.')


def mark_header_data(header):
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtWidgets import QStyleOptionHeader
    from .test_run_widgets import rect_data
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
                column_name=AuditModelTexts.tr("Mark"),
                column_width=section.width(), target_width=header.mark_width(), box=rect_data(indicator),
                shortened=not (header.isVisible() and indicator.isValid() and section.contains(indicator)
                              and viewport.contains(indicator)))


def check_mark_header(values):
    if (values['text'] or values['shortened'] or values['column_width'] != values['target_width']
            or not values.get('column_name') or values['tooltip'] != values['column_name']
            or values['accessible_name'] != values['column_name']):
        raise AssertionError('The marking header needs a full checkbox without text and the name of the marking column.')
