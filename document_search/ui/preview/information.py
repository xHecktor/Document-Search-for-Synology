"""Shared captions and stored values for the preview information layout."""
from PySide6.QtCore import QObject


class InformationTexts(QObject):
    pass


def information_options():
    return (
        (InformationTexts.tr("Beside or below the document"), 'beside'),
        (InformationTexts.tr("As tabs"), 'tabs'),
        (InformationTexts.tr("Automatically"), 'auto'),
    )
