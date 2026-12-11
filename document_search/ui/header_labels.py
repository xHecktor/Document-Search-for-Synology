"""Use the kit's deliberate shortening for shared pane header labels."""
from .kit import ElidedLabel


def elide_header(header):
    for name in ('title', 'detail'):
        old = getattr(header, name)
        label = ElidedLabel(old.text(), header)
        label.setFont(old.font())
        label.setAlignment(old.alignment())
        label.setSizePolicy(old.sizePolicy())
        label.setTextFormat(old.textFormat())
        header.layout().replaceWidget(old, label)
        old.hide()
        old.deleteLater()
        setattr(header, name, label)
    return header
