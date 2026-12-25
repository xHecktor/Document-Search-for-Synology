"""Read-only settings geometry for the acceptance report."""

from PySide6.QtCore import QPoint

from .ui.kit import Form, Section


def widget_height(widget):
    width = widget.width()
    return {
        'width': width,
        'height': widget.height(),
        'min_height': widget.minimumSizeHint().height(),
        'suggestion_height': widget.sizeHint().height(),
        'height_at_width': widget.heightForWidth(width),
    }


def form_rows(form):
    for row in form.rows:
        if not row.label.isVisibleTo(form):
            continue
        widgets = [widget for widget in row.widgets() if widget.isVisibleTo(form)]
        top = min(widget.mapTo(form, QPoint()).y() for widget in widgets)
        bottom = max(widget.mapTo(form, QPoint()).y() + widget.height() for widget in widgets)
        yield {
            'name': row.label.text(),
            'height': bottom - top,
            'elements': [widget_height(widget) for widget in widgets],
        }


def settings_height(host):
    body = host.widget()
    sections = []
    for section in body.findChildren(Section):
        if not section.isVisibleTo(body):
            continue
        sections.append({
            'name': section.title_label.text(),
            'bottom_edge': section.mapTo(body, QPoint()).y() + section.height(),
            **widget_height(section),
        })
    # While reading, the storage locations page shows a status and a progress bar below the sections.
    layout = body.layout()
    visible = [layout.itemAt(i).widget() for i in range(layout.count())]
    bottom = max((widget.geometry().bottom() + 1 for widget in visible
                  if widget is not None and widget.isVisibleTo(body)), default=body.height())
    viewport_height = host.viewport().height()
    return {
        'content': widget_height(body),
        'viewport_height': viewport_height,
        'scrolling_height': host.verticalScrollBar().maximum(),
        'empty_space_bottom': body.height() - bottom,
        'scrollable_empty_space_bottom': max(0, body.height() - max(bottom, viewport_height)),
        'sections': sections,
        'forms': [
            {**widget_height(form), 'rows': list(form_rows(form))}
            for form in body.findChildren(Form) if form.isVisibleTo(body)
        ],
    }
