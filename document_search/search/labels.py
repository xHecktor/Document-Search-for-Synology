"""One non-identifying label display policy for pending and failed catalogs."""

from PySide6.QtCore import QObject


class LabelTexts(QObject):
    pass


def label_names(ids,catalog,*,failed=False):
    missing=LabelTexts.tr('Label not available') if failed else LabelTexts.tr('Loading label')
    return [catalog.get(key,{}).get('name') or missing for key in ids]
