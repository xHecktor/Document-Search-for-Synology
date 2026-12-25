"""Explicit font profile for reproducible Qt acceptance, never production styling."""
from PySide6.QtGui import QFont,QFontInfo

FAMILY='DejaVu Sans'
BASE_POINTS=9
LARGE_POINTS=14


def configure_application(app):
    app.setFont(QFont(FAMILY,BASE_POINTS))


def configure_status_window(window):
    # Same configuration as the unmodified regression test of the result status.
    font=window.font();font.setPointSize(LARGE_POINTS);window.setFont(font)
    for widget in (window.result_status.summary,window.result_status.details_button,
                   window.connection_button,window.transfers.button,window.results_heading):
        widget.setFont(font)


def font_record(widget):
    return dict(family=QFontInfo(widget.font()).family(),points=widget.font().pointSizeF(),dpi=widget.logicalDpiX())
