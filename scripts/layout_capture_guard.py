"""Geometry checks shared by capture runs and synthetic regression tests."""
from document_search.ui.layout_items import application_layouts
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton,QFormLayout,QWidget,QLayout,QLabel,QAbstractButton,QLineEdit,QAbstractSpinBox,QComboBox


def layout_errors(window,*,audit=None):
    errors=[]
    visible=lambda widget:widget is not None and widget.isVisibleTo(window) and QWidget.window(widget) is window
    primary=[]
    for button in window.findChildren(QPushButton):
        if not visible(button) or button.property('layoutGuardException'):continue
        parent=button.parentWidget()
        if parent is not None and button.width()>parent.width()*.60 and button.width()>button.sizeHint().width()+2 and button.property('uiRole') not in {'link','segment'}:
            errors.append(f'Knopf {button.text()!r}: {button.width()} von {parent.width()} px')
        if button.isEnabled() and (button.property('primary') or button.objectName()=='searchButton'):primary.append(button.text())
    if len(primary)>1:errors.append('Mehrere gefüllte Knöpfe: '+', '.join(primary))
    for widget in window.findChildren(QWidget):
        if not visible(widget) or widget.property('layoutGuardException') or not isinstance(widget,(QLabel,QAbstractButton,QLineEdit,QAbstractSpinBox,QComboBox)):continue
        parent=widget.parentWidget()
        if parent is None or widget.width()<=0 or widget.height()<=0:continue
        # A scroll viewport deliberately clips its content; layout children
        # themselves must still fit their direct container.
        rect=parent.rect().adjusted(-2,-2,2,2)
        if not rect.contains(widget.geometry()):errors.append(f'Abgeschnitten: {type(widget).__name__} {widget.objectName() or getattr(widget,"text",lambda:"")()!r} {widget.geometry()} in {parent.rect()}')
    for layout in application_layouts(window):
        items=[]
        for index in range(layout.count()):
            item=layout.itemAt(index);widget=item.widget()
            if visible(widget) and not widget.property('layoutGuardException') and item.geometry().width()>0 and item.geometry().height()>0:items.append((widget,item.geometry()))
        for first,(left,a) in enumerate(items):
            for right,b in items[first+1:]:
                overlap=a.intersected(b)
                if overlap.width()>2 and overlap.height()>2:
                    errors.append(f'Überlappung in {type(layout).__name__}: {type(left).__name__} {getattr(left,"text",lambda:"")()!r} / {type(right).__name__} {getattr(right,"text",lambda:"")()!r}')
    from document_search.ui.kit import Form
    for form in window.findChildren(Form):
        for entry in form.rows:
            if entry.label.isVisibleTo(window) and entry.field.isHidden():
                errors.append('Beschriftung ohne sichtbares Feld: '+entry.label.text())
    for form in (layout for layout in application_layouts(window) if isinstance(layout,QFormLayout)):
        for row in range(form.rowCount()):
            label=form.itemAt(row,QFormLayout.ItemRole.LabelRole);field=form.itemAt(row,QFormLayout.ItemRole.FieldRole)
            if label is None or not visible(label.widget()):continue
            widget=field.widget() if field else None
            if widget is not None and not visible(widget):errors.append('Beschriftung ohne Feld: '+label.widget().text())
    if audit is not None:
        for table in (audit.table,audit.exchange.table):
            if not visible(table):continue
            header=table.horizontalHeader();model=table.model()
            for column in range(model.columnCount()):
                if table.isColumnHidden(column):continue
                caption=str(model.headerData(column,Qt.Orientation.Horizontal) or '')
                minimum=header.fontMetrics().horizontalAdvance(caption)+16
                if table is audit.table:minimum=audit.audit_columns.minimum(column)
                if header.sectionSize(column)<minimum:errors.append(f'Spaltenkopf {caption!r}: {header.sectionSize(column)} statt mindestens {minimum} px')
    return errors


def verify_layout(window,*,audit=None):
    errors=layout_errors(window,audit=audit)
    if errors:raise AssertionError('\n'.join(errors))
