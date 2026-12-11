"""Form fields shared by the NAS and local Photos filters."""

from .kit import Choice, Form, TextField


def photo_filter_form(values, *, label_width, place_options=None):
    form = Form(label_width=label_width)
    fields = {}
    for key, label in (('photo_tag', 'Tag'), ('photo_place', 'Ort'), ('photo_person', 'Person')):
        if key == 'photo_place' and place_options is not None:
            field = Choice(place_options, editable=True)
            field.lineEdit().setMaxLength(512)
            field.setEditText(getattr(values, key))
        else:
            field = TextField()
            field.setMaxLength(512)
            field.setText(getattr(values, key))
        form.add_row(label, field)
        fields[key] = field
    return form, fields


PHOTO_GROUPS = ('photo_places', 'photo_people', 'photo_concepts', 'photo_tags', 'photo_albums')
CAPTURE = 'photo_capture'
GROUP_LABELS = {'photo_places': 'Orte', 'photo_people': 'Personen', 'photo_concepts': 'Themen',
                'photo_tags': 'Tags', 'photo_albums': 'Alben', CAPTURE: 'Aufnahme'}
# Frühere Suchfelder; gespeicherte Werte werden in Kästchen übersetzt (Teil L2).
PHOTO_TERMS = (('photo_tag', 'photo_tags'), ('photo_place', 'photo_places'), ('photo_person', 'photo_people'))


def capture_fields():
    from ..search.result_filters import PHOTO_FACETS
    return tuple(key for key in PHOTO_FACETS if key not in PHOTO_GROUPS)


def group_fields(key):
    return capture_fields() if key == CAPTURE else (key,)


def group_row(choices, key):
    return choices.entries[key].layout().itemAt(0).widget()


def photo_fields():
    """Alle Felder mit Kästchen im Abschnitt „Photos“ (auch bevor seine Gruppen gebaut sind)."""
    return (*PHOTO_GROUPS, *capture_fields())


def add_local_photos_section(panel, layout, settings=None):
    """Abschnitt „Photos“ nach Entwurf seitenleiste-photos-0450.

    Aufbau wie „Dateitypen“: Gruppenzeilen (Kästchen mit Teilzustand, Anzahl,
    Pfeil rechts) in einem ``FacetChoices``; die Einträge stehen eine Stufe
    eingerückt darunter, Orte als Baum. „Aufnahme“ fasst die EXIF-Felder
    zusammen.

    Runde A (7a): Die Gruppen kosten etwa 95 % des Abschnitts (unter Linux 27 von 29 ms, unter Windows
    ein Teil der 281 ms beim Anlegen des Trefferfilters, 0500b Schritt 1). Sie entstehen erst beim ersten
    Aufklappen (``ensure_photo_groups``); bis dahin gelten die Fotofilter aus ``panel.current``.
    """
    from .kit import CheckBox, Section
    from PySide6.QtCore import Qt

    section = Section('Photos', flat=True, collapsible=True, expanded=False, summary_always=True)
    section.summary_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    if settings is not None:
        path = 'result_filters/photos/root/expanded'
        section.set_expanded(settings.value(path, False, type=bool))
        section.toggled.connect(lambda expanded: settings.setValue(path, expanded))
    checkbox = CheckBox('Nur Treffer aus Synology Photos')
    checkbox.toggled.connect(panel.notify)
    section.add(checkbox)
    panel.photo_facets = {}
    panel.photo_groups = None
    panel.photo_capture = None
    panel.photo_settings = settings
    panel.photo_terms = {name: getattr(panel.current, name) for name, _ in PHOTO_TERMS}
    panel.photos_only = checkbox
    panel.photos_section = section
    section.toggled.connect(lambda expanded: expanded and ensure_photo_groups(panel))
    if section.expanded:
        ensure_photo_groups(panel)
    section.hide()
    layout.addWidget(section)


def ensure_photo_groups(panel):
    """Gruppen des Abschnitts „Photos“ bauen, falls noch nicht geschehen; gibt ``panel.photo_groups``."""
    if panel.photo_groups is not None:
        return panel.photo_groups
    from ..search.result_filters import PHOTO_FACETS
    from .facet_choices import FacetChoices
    from .photo_places import PhotoPlaceChoices

    settings = panel.photo_settings
    section = panel.photos_section

    def remember(row, key, default=False):
        if settings is None:
            return
        path = f'result_filters/photos/{key}/expanded'
        row.set_expanded(settings.value(path, default, type=bool))
        row.expanded.connect(lambda expanded: settings.setValue(path, expanded))

    # Teil M12: kein Trennstrich zwischen Kästchen und Gruppen (kein eigener Abschnitt).
    groups = FacetChoices(expandable=True, tristate=True, group_rows=True)
    capture = FacetChoices(expandable=True, tristate=True, group_rows=True)
    section.add(groups)
    groups.sync({}, order=(*PHOTO_GROUPS, CAPTURE), labels=GROUP_LABELS)
    capture.sync({}, order=capture_fields(), labels=PHOTO_FACETS)
    groups.bodies[CAPTURE].layout().addWidget(capture)
    facets = {}
    for owner, keys in ((groups, (*PHOTO_GROUPS, CAPTURE)), (capture, capture_fields())):
        for key in keys:
            row = group_row(owner, key)
            row.checkbox.clicked.connect(lambda _checked=False, key=key: panel.choose_photo_group(key))
            remember(row, key)
            if key == CAPTURE:
                continue
            label = PHOTO_FACETS.get(key, GROUP_LABELS.get(key, key))
            choices = PhotoPlaceChoices() if key == 'photo_places' else FacetChoices(staged=True, search_label=label)
            choices.changed.connect(panel.notify)
            owner.bodies[key].layout().addWidget(choices)
            facets[key] = row, choices
    panel.photo_facets = facets
    panel.photo_groups = groups
    panel.photo_capture = capture
    restoring, panel.restoring = panel.restoring, True
    try:
        panel.sync_photo_facets()
    finally:
        panel.restoring = restoring
    return groups
