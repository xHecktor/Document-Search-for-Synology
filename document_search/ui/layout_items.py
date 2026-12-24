"""Explicit ownership for items removed from application-created Qt layouts."""
from PySide6.QtWidgets import QLayout
from shiboken6 import createdByPython,delete,isValid


def application_layouts(window):
    # Qt rebuilds private layouts (notably QStatusBar) without notifying Python
    # about their non-QObject spacer items. Never create wrappers for those items.
    return [layout for layout in window.findChildren(QLayout) if createdByPython(layout)]


def delete_layout_item(item):
    """Delete a detached widget/spacer item, retaining its widget's Qt owner."""
    if item is None:return
    if item.layout() is not None:raise ValueError('A child layout must be transferred or cleared explicitly')
    delete(item)


def take_widget(layout,index,*,retire=False):
    item=layout.takeAt(index)
    if item is None:return None
    widget=item.widget()
    if retire and widget is not None:widget.hide();widget.deleteLater()
    delete_layout_item(item)
    return widget


def take_form_widgets(form,row,*,discard_label=False):
    entry=form.row_of(row) if not isinstance(row,int) else form.rows[row]
    if entry is None:raise ValueError('Field without a form row')
    entry=form.take_row(entry);label,field,action,help_widget=entry.parts()
    for extra in (action,help_widget):
        if extra is not None:extra.hide();extra.deleteLater()
    if discard_label:label.hide();label.deleteLater();label=None
    return label,field


def clear_layout(layout):
    while layout.count():
        item=layout.takeAt(0);child=item.layout()
        if child is not None:
            clear_layout(child);child.setParent(None);delete(child)
        else:
            widget=item.widget()
            if widget is not None:widget.hide();widget.deleteLater()
            delete_layout_item(item)


def release_flow_items(items):
    # Python-owned items are released when the layout wrapper is destroyed. Do not
    # delete them from QObject.destroyed inside Shiboken invalidation.
    while items:
        item=items.pop()
        if isValid(item):delete(item)
