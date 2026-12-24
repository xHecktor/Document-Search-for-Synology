"""Complete editor including separate kind and Drive label parameters.

Special rows take part in the same structural undo history. Saved queries keep
kind/labels/label_match at their existing positions, never in extra_criteria.
"""

from .theme import set_spacing
from dataclasses import replace
from PySide6.QtCore import QObject
import json
from ..search.nas_query import thaw
from .criteria_dialog import CriteriaDialog


class NasQueryDialogTexts(QObject):
    pass


class NasQueryDialog(CriteriaDialog):
    def __init__(self, query, parent=None, *, labels_connector=None, **kwargs):
        self.query_base = query
        self.labels_connector = labels_connector
        self.special_picker = None
        rows = [thaw(item) for item in query.extra_criteria]
        if query.kind != 'all':
            rows.append(dict(special='kind', kind=query.kind))
        if query.labels:
            rows.append(dict(special='labels', labels=query.labels, label_match=query.label_match))
        super().__init__(rows, parent, **kwargs)
        self.labels_updated()

    def align_special_rows(self):
        regular=[row for row in self.rows() if not hasattr(row,'special')]
        if not regular:
            return
        reference=regular[0]
        for row in self.rows():
            if not hasattr(row,'special'):
                continue
            for name in ('field','operator'):
                widget=getattr(row,name)
                width=getattr(reference,name).width()
                if width>0 and (widget.minimumWidth()!=width or widget.maximumWidth()!=width):
                    widget.setFixedWidth(width)
            from .theme import inherit_spacing
            inherit_spacing(row.row,reference.row)
            if not getattr(row,'alignment_spacer',False) and row.special=='labels':
                row.row.insertStretch(row.row.count()-1,1)
                row.alignment_spacer=True
            row.row.invalidate()
            row.layout().invalidate()
            row.layout().activate()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0,self,self.align_special_rows)

    def update_count(self):
        super().update_count()
        self.align_special_rows()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0,self,self.align_special_rows)

    def fit_size(self, available):
        super().fit_size(available)
        if any(getattr(row, 'special', None) == 'labels' for row in self.rows()):
            # Reserve the actual shared label control, not a metadata-row probe.
            preferred = self.sizeHint().height() + self.container.sizeHint().height()
            self.resize(self.width(), min(int(available.height() * .85), max(self.height(), preferred)))

    def make_row(self, condition=None, removable=True, *, replacement=False):
        if condition and 'special' in condition:
            from .special_condition import SpecialConditionRow
            if any(getattr(row, 'special', None) == condition['special'] for row in self.rows()):
                return None
            row = SpecialConditionRow(condition)
            row.changed.connect(self.schedule_update)
            row.remove_requested.connect(self.remove_entry)
            if row.special == 'labels':
                from PySide6.QtCore import QTimer
                row.value.catalog_changed.connect(lambda:QTimer.singleShot(0,self,self.labels_updated))
                row.value.accepted.connect(self.validate)
                if self.labels_connector:
                    self.labels_connector(row.value)
            return row
        return super().make_row(condition, removable, replacement=replacement)

    def add(self, condition=None):
        if condition is None and self.interaction:
            from .filter_picker import FilterPicker
            if self.special_picker is None:
                self.special_picker = FilterPicker(self.add_button, settings=self.settings, show_footer=False,
                    available_specials=lambda: {'kind', 'labels'} - {getattr(row, 'special', '') for row in self.rows()})
                self.special_picker.field_chosen.connect(self.add_field)
            self.special_picker.open_at(self.add_button)
            return None
        return super().add(condition)

    def add_field(self, field):
        if field in {'kind', 'labels'}:
            row = self.interaction.add(dict(special=field))
        else:
            from ..search.criteria import presented_operators
            from .condition_row import default_condition
            key, label, operator = presented_operators(field)[0]
            row = self.interaction.add(default_condition(field, 'atleast' if key == 'on' else operator))
        if row:
            self.scroll.ensureWidgetVisible(row)
            value = getattr(row.value, 'search', getattr(row.value, 'editor', row.value))
            value.setFocus()

    def done(self, result):
        if self.special_picker:
            self.special_picker.hide()
        super().done(result)

    def conditions(self):
        return tuple(entry.condition() for entry in self.entries() if not hasattr(entry, 'special'))

    def query(self):
        fields = dict(kind='all', labels=(), label_match=self.query_base.label_match,
                      extra_criteria=self.conditions())
        for entry in self.entries():
            if hasattr(entry, 'special'):
                fields.update({k: v for k, v in entry.condition().items() if k != 'special'})
        if fields['labels'] and not self.query_base.labels:
            fields['where'] = 'everywhere'
        elif not fields['labels'] and self.query_base.labels:
            fields['label_match'] = 'any'
            if self.query_base.where == 'mydrive':
                fields['where'] = 'ordinary'
        return replace(self.query_base, **fields)

    def summary_suffix(self):
        return [item.text for item in self.query().summary_items(self.directory) if item.key in {'kind', 'labels'}]

    def labels_updated(self):
        catalog={}
        for row in self.rows():
            if getattr(row,'special',None)=='labels':
                catalog.update({item['label_id']:item for item in row.value.catalog})
        if catalog:
            self.directory['labels']=catalog
        if hasattr(self,'update_timer'):
            self.update_count()

    def update_logic_hint(self):
        super().update_logic_hint()
        from ..drive.query import SUPPORTED
        from PySide6.QtWidgets import QLabel
        active=any(getattr(row,'special',None)=='labels' and row.value.values() for row in self.rows())
        for row in self.rows():
            if hasattr(row,'special'):
                continue
            if not hasattr(row,'drive_warning'):
                from .kit import Hint
                #: Note under a condition whose field Synology Drive lacks while labels are chosen.
                row.drive_warning=Hint(NasQueryDialogTexts.tr('not available in Drive; with a label there are no results'),row,tone='warning')
                row.drive_warning.setWordWrap(True)
                from .theme import role

                row.layout().addWidget(row.drive_warning)
            unsupported=active and row.field.currentData() not in SUPPORTED
            row.drive_warning.setVisible(unsupported)
            row.setProperty('driveUnsupported',unsupported)
            row.updateGeometry()

    def update_native_preview(self):
        if not self.native_view:
            return
        from ..errors import SearchError
        try:
            query = self.query()
            values = query.criteria()
            if query.labels:
                values = dict(criteria_list=values)
                requests = [[key] for key in query.labels] if query.label_match == 'all' else [list(query.labels)]
                # Keys and values of this preview are explanations for the reader, not request fields.
                values['Synology Drive'] = {
                    NasQueryDialogTexts.tr('Requests (label parameters)'): [dict(labels=labels) for labels in requests],
                    NasQueryDialogTexts.tr('Combined in the application'): (
                        NasQueryDialogTexts.tr('Intersection of the file IDs (AND)') if query.label_match == 'all'
                        #: Labels combined with "or" in the request preview.
                        else NasQueryDialogTexts.tr('OR')),
                }
                values[NasQueryDialogTexts.tr('Note')] = NasQueryDialogTexts.tr(
                    'With labels only Drive is searched. The Universal Search criteria_list is shown here for comparison and is not sent.')
            self.native_preview.setPlainText(json.dumps(values, ensure_ascii=False, indent=2))
        except SearchError as error:
            #: %1 is the reason why the search conditions cannot be sent yet.
            self.native_preview.setPlainText(NasQueryDialogTexts.tr('Not yet valid: %1').replace('%1', str(error)))

    def validate(self):
        from ..errors import SearchError
        
        from document_search.ui.message_dialog import MessageBox
        try:
            self.query().criteria()
        except SearchError as error:
            MessageBox.warning(self, NasQueryDialogTexts.tr('Check search conditions'), str(error))
            return
        super().validate()
