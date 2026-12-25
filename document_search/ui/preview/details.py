"""Matches and metadata beside the preview."""
from PySide6.QtCore import QObject,Signal,Qt
from PySide6.QtWidgets import QWidget, QLayout, QSizePolicy, QVBoxLayout, QLabel, QTableWidgetItem
from ...config.legacy_names import MATCH_EXPANDED_KEY
from ...formatting import datetime_text
from ..theme import set_enabled
from ..kit import Button, ElidedLabel, Heading, Hint, ScrollPane, Section, TextView, tokens
from ..metadata_form import MetadataForm, metadata_label, metadata_value
from ...search.query import positive_terms
from ...search.filters import modified_datetime
from .excerpt import ExcerptPresentation, nas_excerpt



class DetailsTexts(QObject):
    pass


def labels_caption():
    """Name of the metadata row with the labels, for callers that look the row up."""
    return DetailsTexts.tr("Labels")


def size_caption():
    return DetailsTexts.tr("Size")


def folder_path(path,is_dir=False):
    import ntpath,posixpath
    separator='\\' if '\\' in path else '/'
    module=ntpath if separator=='\\' else posixpath
    return (path if is_dir else module.dirname(path)).rstrip('/\\')+separator if path else ''

def spelling_sentence(hit):
    """Sentence below the match of a result from "Spellings in content"."""
    if getattr(hit, 'spelling_source', '') != 'content' or not getattr(hit, 'spelling_found', ''):
        return ''
    from ...search.content_spellings import I_FOR_L, L_FOR_I, LIGATURE, LINE_END, SPLIT, STORED

    detail_labels = {
        I_FOR_L: DetailsTexts.tr("i instead of l"),
        L_FOR_I: DetailsTexts.tr("l instead of i"),
        LIGATURE: DetailsTexts.tr("Ligature"),
        LINE_END: DetailsTexts.tr("split at end of line"),
        SPLIT: DetailsTexts.tr("split"),
        STORED: DetailsTexts.tr("umlaut stored differently"),
    }
    code = hit.spelling_detail or hit.spelling
    detail = detail_labels.get(code, code)
    if detail:
        return DetailsTexts.tr("Found as “%1” (%2).").replace("%1", hit.spelling_found).replace("%2", detail)
    return DetailsTexts.tr("Found as “%1”.").replace("%1", hit.spelling_found)


def preview_size(value, *, exact=False):
    from ...formatting import exact_size, file_size

    if value is None:
        return DetailsTexts.tr("Unknown size")
    return (exact_size if exact else file_size)(value)


def source_labels():
    return {"name":DetailsTexts.tr("Filename match"),"content":DetailsTexts.tr("Full text"),"both":DetailsTexts.tr("Name and full text"),"unknown":DetailsTexts.tr("Unassigned")}


class PreviewDetails(QObject):
    snippet_requested=Signal(int)
    terms_changed=Signal(object)
    visibility_changed=Signal(bool)
    toolbar_changed=Signal()
    snippet_changed=Signal()
    document_move_requested=Signal(int)
    def __init__(self,title,*,settings=None,parent=None):
        super().__init__(parent)
        body = QWidget()
        self.widget = ScrollPane(body)
        self.title = title
        self.photo_files = None
        self.mapping_confirmed = False
        self.label_names = {}
        self.terms = []
        self.storage_hit = None
        self._metadata_loading = False
        self.snippet_source = ''
        self._shown_place = None
        self._reset_match()

        if settings is not None and settings.contains(MATCH_EXPANDED_KEY):
            if not settings.contains('preview/match_expanded'):
                settings.setValue('preview/match_expanded', settings.value(MATCH_EXPANDED_KEY, True, type=bool))
            settings.remove(MATCH_EXPANDED_KEY)
        expanded = settings.value('preview/match_expanded', True, type=bool) if settings is not None else True
        self.match_section = Section(
            DetailsTexts.tr("Match"), body, collapsible=True, expanded=expanded, summary_always=True, flat=True,
        )
        self.match_section.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.match_section.header.layout().setSpacing(tokens.SPACE_S)
        if settings is not None:
            self.match_section.toggled.connect(lambda value: settings.setValue('preview/match_expanded', value))
        self.match_section.hide()
        self.snippet_title = self.match_section.title_label
        self.snippet_counter = self.match_section.summary_label
        self.snippet_counter.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.snippet = self.match_section.add(TextView(links=False, max_lines=4))
        self.excerpt = ExcerptPresentation(self.snippet)
        self.snippet_previous = Button(DetailsTexts.tr("Back"))
        self.snippet_next = Button(DetailsTexts.tr("Next"))
        self.snippet_previous.clicked.connect(lambda: self.move_snippet(-1))
        self.snippet_next.clicked.connect(lambda: self.move_snippet(1))
        buttons = [self.snippet_previous, self.snippet_next]
        # Notice "only in the NAS index" in the button row (warning color below the note).
        self.snippet_footer = self.match_section.set_footer(buttons, warning='')
        self.snippet_warning = self.snippet_footer.warning
        self.spelling_note = self.snippet_footer.note
        self.spelling_note.setTextFormat(Qt.TextFormat.PlainText)
        badge = self.match_section.badge
        # Give the source or search term the flexible space beside the fixed counter.
        original = badge.label
        badge.label = ElidedLabel(parent=badge)
        badge.label.setFont(original.font())
        badge.label.setTextFormat(Qt.TextFormat.PlainText)
        badge.layout().removeWidget(original)
        original.deleteLater()
        badge.layout().addWidget(badge.label)

        detail_layout = QVBoxLayout(body)
        detail_layout.setSizeConstraints(QLayout.SizeConstraint.SetDefaultConstraint,
                                         QLayout.SizeConstraint.SetMinimumSize)
        detail_layout.setContentsMargins(tokens.SPACE_XL, 0, tokens.SPACE_M, 0)
        detail_layout.addWidget(self.match_section)
        self.metadata_heading = Heading(DetailsTexts.tr("File information"), level=2)
        detail_layout.addWidget(self.metadata_heading)
        self.metadata = MetadataForm(body, settings=settings)
        detail_layout.addWidget(self.metadata)
        self.metadata_pending = Hint(DetailsTexts.tr("Loading more information …"))
        self.metadata_pending.hide()
        detail_layout.addWidget(self.metadata_pending)
        detail_layout.addStretch(1)

    def has_content(self):
        return bool(self.metadata.rowCount()) or not self.match_section.isHidden()

    def refresh_visibility(self):
        has_content = self.has_content()
        self.metadata_pending.setVisible(self._metadata_loading)
        self.visibility_changed.emit(has_content)

    def _reset_match(self):
        self.current_snippets = ()
        self.snippet_offset = 0
        self.snippet_total = 0
        self._nas_text = ''
        self._nas_error = ''
        self._nas_exact_unavailable = False
        self._document_match = None
        self._search_missed = False
        self._user_query = ''
        self._waiting_for_match = False

    def clear_details(self):
        self.storage_hit = None
        self._metadata_loading = False
        self.photo_files = None
        if hasattr(self, 'file_icon_label'):
            self.file_icon_label.hide()
        self.title.setObjectName("previewTitle")
        self.title.setText(DetailsTexts.tr("Preview"))
        self.metadata.setRowCount(0)
        self.terms = []
        self.terms_changed.emit(self.terms)
        self._reset_match()
        self._render_match()
        self.refresh_visibility()
        self.toolbar_changed.emit()

    def update_availability(self,path,*,mapping_confirmed=None):
        if mapping_confirmed is not None:self.mapping_confirmed=mapping_confirmed
        """Refresh metadata without resetting the document or its current page."""
        from ...storage_status import details_status_text,storage_description
        hit=getattr(self,"storage_hit",None)
        for row in range(self.metadata.rowCount()):
            label = self.metadata.item(row, 0)
            if label and label.text() == DetailsTexts.tr("Windows folder"):
                item = self.metadata.item(row, 1)
                item.setText(folder_path(path.path,getattr(hit,'is_dir',False)) if path else DetailsTexts.tr("Unassigned"))
                self.metadata.full_paths[DetailsTexts.tr("Windows folder")]=path.path if path else ''
                item.setToolTip("")
            if label and label.text() == DetailsTexts.tr("Availability"):
                item = self.metadata.item(row, 1)
                item.setText(details_status_text(path,hit))
                item.setToolTip("")
            if label and label.text()==DetailsTexts.tr("Storage evidence") and hit:
                self.metadata.item(row,1).setText(storage_description(hit,path,mapping_configured=self.mapping_confirmed))


    def show_details(self, hit, path, keyword, *, label_names=None, mapping_confirmed=False, companions=()):
        self.select_hit(hit, keyword)
        self.populate_metadata(hit, path, label_names=label_names, mapping_confirmed=mapping_confirmed, companions=companions)

    def select_hit(self, hit, keyword, *, loading=False):
        if self.storage_hit != hit:
            self.widget.verticalScrollBar().setValue(0)
        self.storage_hit = hit
        self._metadata_loading = loading
        if loading:
            self.metadata.setRowCount(1)
            self.metadata.setItem(0, 0, QTableWidgetItem(DetailsTexts.tr("Name")))
            self.metadata.setItem(0, 1, QTableWidgetItem(hit.name))
        self.photo_files = None
        self._reset_match()
        self.terms = [hit.spelling_found] if getattr(hit, 'spelling_source', '') == 'content' and hit.spelling_found else positive_terms(keyword)
        self.terms_changed.emit(self.terms)
        self.current_snippets = tuple(text for text in hit.snippets if text.strip()) if hit.readable else ()
        self._waiting_for_match = not self.match_section.isHidden() and hit.readable and not hit.is_dir and bool(self.terms)
        if self.current_snippets:
            self.show_fragment({'text': self.current_snippets[0], 'total': len(self.current_snippets)}, 0)
        else:
            self._render_match()
        self.refresh_visibility()
        self.title.setObjectName("previewFilename")
        self.title.setText(hit.name)
        from ..kit.file_icons import file_kind, file_pixmap
        self.title.setProperty('fileKind',file_kind(hit.extension,is_dir=hit.is_dir))
        header=self.title.parentWidget()
        if header and header.layout():
            if not hasattr(self,'file_icon_label'):
                self.file_icon_label=QLabel(header);header.layout().insertWidget(0,self.file_icon_label)
            self.file_icon_label.setPixmap(file_pixmap(file_kind(hit.extension,is_dir=hit.is_dir),self.title))
            self.file_icon_label.show()
        self.title.setToolTip(hit.name)

    def metadata_rows(self, hit, path):
        from ...storage_status import details_status_text
        size = preview_size(hit.size)
        modified = modified_datetime(hit.modified)
        rows = [
            (DetailsTexts.tr("Name"), hit.name),
            (DetailsTexts.tr("Type"), DetailsTexts.tr("Folder") if hit.is_dir else hit.extension.upper() or DetailsTexts.tr("File")),
            (DetailsTexts.tr("Size"), size),
            (
                DetailsTexts.tr("Modified"),
                (
                    datetime_text(modified)
                    if modified
                    else hit.modified or "—"
                ),
            ),
            (DetailsTexts.tr("NAS folder"), folder_path(hit.share_path,hit.is_dir)),
            (DetailsTexts.tr("Windows folder"), folder_path(path.path,hit.is_dir) if path else DetailsTexts.tr("Unassigned")),
            (DetailsTexts.tr("Availability"), details_status_text(path,hit)),
            (DetailsTexts.tr("Match source"), DetailsTexts.tr("Photos") if hit.source == 'photos' else DetailsTexts.tr("Universal Search and Photos") if hit.from_photos
             else source_labels().get(hit.match_source, "Synology Drive" if hit.source == "drive" else DetailsTexts.tr("Unassigned"))),
            (DetailsTexts.tr("Readable"), DetailsTexts.tr("Yes") if hit.readable else DetailsTexts.tr("No")),
        ]
        if hit.labels:
            names = self.label_names
            from ...search.labels import label_names
            rows.append((DetailsTexts.tr("Labels"), ", ".join(label_names(hit.labels,names))))
        from ...storage_status import storage_description
        rows.append((DetailsTexts.tr("Storage evidence"),storage_description(hit,path,mapping_configured=self.mapping_confirmed)))
        for label, value in hit.metadata:
            date = (
                modified_datetime(value)
                if label in {"Created", "Last used", "Taken"}
                else None
            )
            from ...preview.pdf_metadata import decode_text
            rows.append((metadata_label(label), datetime_text(date) if date else metadata_value(label, decode_text(value))+(" px" if label in {"Width", "Height"} else "")))
        captured=next((row for row in rows if row[0]==metadata_label('Taken')),None)
        if captured:rows.remove(captured);rows.insert(4,captured)
        return rows

    def populate_metadata(self, hit, path, *, label_names=None, mapping_confirmed=False, companions=()):
        self._metadata_loading = False
        self.label_names = dict(label_names or {})
        self.mapping_confirmed = mapping_confirmed
        self.photo_files = None
        rows = self.metadata_rows(hit, path)
        self.metadata.full_paths={DetailsTexts.tr("NAS folder"):hit.share_path,DetailsTexts.tr("Windows folder"):path.path if path else ""}
        self.metadata.setRowCount(len(rows))
        for row, (label, value) in enumerate(rows):
            self.metadata.setItem(row, 0, QTableWidgetItem(label))
            item = QTableWidgetItem(value)
            item.setToolTip(preview_size(hit.size, exact=True) if label==DetailsTexts.tr("Size") else "")
            self.metadata.setItem(row, 1, item)
            if label == DetailsTexts.tr("Availability"):
                self.update_availability(path)
        self.update_photo_companions(companions)
        self.refresh_visibility()
        from ...search.encoding import zip_codepoints
        if zip_codepoints(hit.name,hit.extension,source=hit.source):
            self.metadata.labels[DetailsTexts.tr("Name")].setToolTip(DetailsTexts.tr("Unreadable characters from the NAS index"))

    def update_photo_companions(self, companions):
        from ..kit import Form, Hint, PathLabel, Section

        if self.photo_files is not None:
            section, previous = self.photo_files
            if previous == companions:
                return
            self.metadata.column.removeWidget(section)
            section.hide()
            section.deleteLater()
            self.photo_files = None
        if not companions:
            return
        section = Section(DetailsTexts.tr("Capture files"), flat=True)
        form = section.add(Form(label_width=80))
        for hit in (self.storage_hit, *(raw for raw, _ in companions)):
            extension = hit.extension.upper()
            form.add_row(DetailsTexts.tr("%1 path").replace("%1", extension), PathLabel(hit.share_path, wrap=True))
            form.add_row(DetailsTexts.tr("%1 size").replace("%1", extension), Hint(preview_size(hit.size, exact=True)))
        self.metadata.column.insertWidget(1, section)
        self.photo_files = section, companions

    def show_photos_details(self, rows, *, coordinates=None, map_provider='osm', notice='', show_on_map=None):
        if not rows and not coordinates and not notice:
            return
        from PySide6.QtCore import QUrl
        from ... import external
        from ..kit import Chip, Form, Hint, Link, Rating, Section

        section = Section(DetailsTexts.tr("Synology Photos"), flat=True)
        if rows or coordinates:
            form = Form(label_width=80)
            for label, value in rows:
                if label == 'Estimated location':
                    label = DetailsTexts.tr("Estimated location")
                    form.add_row(label, Chip(value, tone='warning'))
                    continue
                if label == 'Rating':
                    label = DetailsTexts.tr("Rating")
                    form.add_row(label, Rating(int(value)))
                    continue
                label = metadata_label(label)
                text = QLabel(value)
                text.setTextFormat(Qt.TextFormat.PlainText)
                text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                text.setWordWrap(True)
                form.add_row(label, text)
            if coordinates is not None:
                lat, lon = coordinates
                location = f'{lat:.5f}, {lon:.5f}'
                url = QUrl(f'https://www.google.com/maps?q={lat},{lon}' if map_provider == 'google'
                           else f'https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=17/{lat}/{lon}')
                browser = Link(DetailsTexts.tr("Open in browser"))
                browser.clicked.connect(lambda: external.open_url(url))
                if show_on_map is not None:
                    embedded = Link(DetailsTexts.tr("Show on map"))
                    embedded.clicked.connect(show_on_map)
                    form.add_row(location, embedded, browser)
                else:
                    form.add_row(location, browser)
            section.add(form)
        if notice:
            section.add(Hint(notice))
        layout = self.metadata.column
        layout.insertWidget(max(0, layout.count() - 1), section)


    def update_pdf_metadata(self,rows):
        if not rows:return
        current=[(self.metadata.item(row,0).text(),self.metadata.item(row,1).text()) for row in range(self.metadata.rowCount()) if row!=self.metadata.group_row]
        merged=dict(current);merged.update((metadata_label(label), value) for label, value in rows);self.metadata.setRowCount(len(merged))
        for row,(label,value) in enumerate(merged.items()):self.metadata.setItem(row,0,QTableWidgetItem(label));self.metadata.setItem(row,1,QTableWidgetItem(value))

    def move_snippet(self, delta):
        if self._document_match is not None:
            self.document_move_requested.emit(delta)
            return
        self.move_nas(delta)

    def move_nas(self, delta):
        target = self.snippet_offset + delta
        if not self._nas_exact_unavailable and 0 <= target < self.snippet_total:
            if target < len(self.current_snippets):
                self.show_fragment({'text': self.current_snippets[target], 'total': self.snippet_total}, target)
            self.snippet_requested.emit(target)

    def show_fragment(self, fragment, offset):
        text = fragment.get('text', '')
        if text.strip():
            self._nas_text = text
            self.snippet_offset = offset
            self.snippet_total = max(offset + 1, fragment.get('total', 0))
            self._nas_error = ''
            self._nas_exact_unavailable = False
            self._render_match()

    def disable_exact_highlights(self):
        self._nas_exact_unavailable = True
        self.set_nas_error(DetailsTexts.tr("DSM does not provide exact matches for this session"))

    def set_nas_error(self, message):
        self._nas_error = message
        self._render_match()

    def set_user_query(self, query):
        self._user_query = query.strip()
        self._search_missed = False
        self._render_match()

    def show_document_match(self, index, count, context):
        if self.storage_hit is not None:
            self._document_match = index, count, context
            self._waiting_for_match = False
            self._search_missed = False
            self._render_match()

    def finish_without_document_match(self, searched):
        self._document_match = None
        self._waiting_for_match = False
        self._search_missed = searched
        self._render_match()

    def navigation(self):
        if self._document_match is not None:
            return True, True
        if self._nas_exact_unavailable:
            return False, False
        return self.snippet_offset > 0, self.snippet_offset + 1 < self.snippet_total

    def _render_match(self):
        source, parts, index, count, tooltip = '', (), -1, 0, ''
        hit = self.storage_hit
        if self._document_match is not None:
            index, count, context = self._document_match
            source, parts = 'document', context.parts()
        elif self._nas_text:
            from ...search.encoding import zip_codepoints

            source = 'nas'
            terms = (self._user_query,) if self._user_query else self.terms
            parts = nas_excerpt(self._nas_text, terms).parts(context=len(self._nas_text))
            index, count = self.snippet_offset, self.snippet_total
            if hit and zip_codepoints(hit.name, hit.extension, (self._nas_text,), source=hit.source, include_name=False):
                tooltip = DetailsTexts.tr("Unreadable characters from the NAS index")
            else:
                tooltip = self._nas_error

        place = source, index, count, parts
        if place != self._shown_place:
            self.excerpt.set_parts(parts)
            self.excerpt.center_timer.start(0)
            self._shown_place = place

        self.snippet_source = source
        counter = f'{index + 1} / {count}' if source else ''
        self.match_section.set_summary(counter)
        self.snippet_counter.setMinimumWidth(self.snippet_counter.fontMetrics().horizontalAdvance(counter))
        for widget in (self.snippet, self.snippet_title, self.snippet_counter):
            if widget.toolTip() != tooltip:
                widget.setToolTip(tooltip)
        note = spelling_sentence(hit)
        if note != self.spelling_note.text():
            self.snippet_footer.set_note(note)
        warning = DetailsTexts.tr("Match found only in the NAS index") if self._search_missed and source == 'nas' else ''
        if warning != self.snippet_warning.text():
            self.snippet_footer.set_warning(warning)
        for button, available in zip((self.snippet_previous, self.snippet_next), self.navigation()):
            reason = self._nas_error if source == 'nas' and self._nas_exact_unavailable else DetailsTexts.tr("No further match is available.")
            set_enabled(button, available, reason)
        self.update_badge()
        visible = bool(source) or self._waiting_for_match
        if self.match_section.isHidden() == visible:
            self.match_section.setVisible(visible)
            self.refresh_visibility()
        self.snippet_changed.emit()

    def update_badge(self):
        # Section.set_badge shortens the text itself; the full text is in the tooltip.
        full = DetailsTexts.tr("Search: %1").replace("%1", self._user_query) if self._user_query else DetailsTexts.tr("from the NAS index") if self.snippet_source == 'nas' else ''
        if full != self.match_section.badge.toolTip():
            self.match_section.set_badge(full)
            self.match_section.badge.label.setToolTip(full)
