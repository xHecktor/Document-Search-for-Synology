"""Read-only settings geometry for the acceptance report."""

from PySide6.QtCore import QPoint

from .ui.kit import Form, Section


def widget_height(widget):
    width = widget.width()
    return {
        'breite': width,
        'hoehe': widget.height(),
        'mindesthoehe': widget.minimumSizeHint().height(),
        'vorschlag_hoehe': widget.sizeHint().height(),
        'hoehe_bei_breite': widget.heightForWidth(width),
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
            'hoehe': bottom - top,
            'elemente': [widget_height(widget) for widget in widgets],
        }


def settings_height(host):
    body = host.widget()
    sections = []
    for section in body.findChildren(Section):
        if not section.isVisibleTo(body):
            continue
        sections.append({
            'name': section.title_label.text(),
            'unterkante': section.mapTo(body, QPoint()).y() + section.height(),
            **widget_height(section),
        })
    # While reading, the storage locations page shows a status and a progress bar below the sections.
    layout = body.layout()
    visible = [layout.itemAt(i).widget() for i in range(layout.count())]
    bottom = max((widget.geometry().bottom() + 1 for widget in visible
                  if widget is not None and widget.isVisibleTo(body)), default=body.height())
    viewport_height = host.viewport().height()
    return {
        'inhalt': widget_height(body),
        'sichtfenster_hoehe': viewport_height,
        'bildlauf_hoehe': host.verticalScrollBar().maximum(),
        'leerraum_unten': body.height() - bottom,
        'scrollbarer_leerraum_unten': max(0, body.height() - max(bottom, viewport_height)),
        'abschnitte': sections,
        'formulare': [
            {**widget_height(form), 'zeilen': list(form_rows(form))}
            for form in body.findChildren(Form) if form.isVisibleTo(body)
        ],
    }
