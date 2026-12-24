"""Form fields shared by the NAS and local Photos filters."""

from PySide6.QtCore import QObject

from .kit import Choice, Form, TextField


class PhotoFilterTexts(QObject):
    pass


def photo_filter_form(values, *, label_width, place_options=None):
    form = Form(label_width=label_width)
    fields = {}
    #: Photo search fields: tag, place and person of a photo.
    labels = (('photo_tag', PhotoFilterTexts.tr("Tag")), ('photo_place', PhotoFilterTexts.tr("Place")),
              ('photo_person', PhotoFilterTexts.tr("Person")))
    for key, label in labels:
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


def group_labels():
    """Captions of the Photos groups in the interface language."""
    return {'photo_places': PhotoFilterTexts.tr("Places"), 'photo_people': PhotoFilterTexts.tr("People"),
            'photo_concepts': PhotoFilterTexts.tr("Topics"), 'photo_tags': PhotoFilterTexts.tr("Tags"),
            'photo_albums': PhotoFilterTexts.tr("Albums"),
            #: Photos group of the capture fields (camera, lens, date …).
            CAPTURE: PhotoFilterTexts.tr("Capture")}


# Earlier search fields; saved values are turned into check boxes.
PHOTO_TERMS = (('photo_tag', 'photo_tags'), ('photo_place', 'photo_places'), ('photo_person', 'photo_people'))


def capture_fields():
    from ..search.result_filters import PHOTO_FACETS
    return tuple(key for key in PHOTO_FACETS if key not in PHOTO_GROUPS)


def capture_labels():
    """Captions of the capture fields in the interface language."""
    from .result_filter_labels import filter_labels
    labels = filter_labels()
    return {key: labels[key] for key in capture_fields()}


def group_fields(key):
    return capture_fields() if key == CAPTURE else (key,)


def group_row(choices, key):
    return choices.entries[key].layout().itemAt(0).widget()


def photo_fields():
    """All checkbox fields in the "Photos" section (also before its groups are built)."""
    return (*PHOTO_GROUPS, *capture_fields())


def add_local_photos_section(panel, layout, settings=None):
    """The "Photos" section.

    Built like "File types": group rows (checkbox with partial state, count, arrow
    on the right) in one ``FacetChoices``; the entries are indented one level
    below, places as a tree. "Capture" combines the EXIF fields.

    The groups take about 95 % of the section's time (27 of 29 ms on Linux; on Windows
    part of the 281 ms for creating the result filters, 0500b step 1). They are built only
    on the first expansion (``ensure_photo_groups``); until then the photo filters from
    ``panel.current`` apply.
    """
    from .kit import CheckBox, Section
    from PySide6.QtCore import Qt

    #: Name of the Synology Photos section of the hit filters.
    section = Section(PhotoFilterTexts.tr("Photos"), flat=True, collapsible=True, expanded=False, summary_always=True)
    section.summary_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    if settings is not None:
        path = 'result_filters/photos/root/expanded'
        section.set_expanded(settings.value(path, False, type=bool))
        section.toggled.connect(lambda expanded: settings.setValue(path, expanded))
    checkbox = CheckBox(PhotoFilterTexts.tr("Only results from Synology Photos"))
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
    """Build the groups of the "Photos" section if not done yet; returns ``panel.photo_groups``."""
    if panel.photo_groups is not None:
        return panel.photo_groups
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

    # No separator line between checkboxes and groups (not a section of its own).
    groups = FacetChoices(expandable=True, tristate=True, group_rows=True)
    capture = FacetChoices(expandable=True, tristate=True, group_rows=True)
    section.add(groups)
    labels = {**group_labels(), **capture_labels()}
    groups.sync({}, order=(*PHOTO_GROUPS, CAPTURE), labels=labels)
    capture.sync({}, order=capture_fields(), labels=labels)
    groups.bodies[CAPTURE].layout().addWidget(capture)
    facets = {}
    for owner, keys in ((groups, (*PHOTO_GROUPS, CAPTURE)), (capture, capture_fields())):
        for key in keys:
            row = group_row(owner, key)
            row.checkbox.clicked.connect(lambda _checked=False, key=key: panel.choose_photo_group(key))
            remember(row, key)
            if key == CAPTURE:
                continue
            choices = (PhotoPlaceChoices() if key == 'photo_places'
                       else FacetChoices(staged=True, search_label=labels[key]))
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
