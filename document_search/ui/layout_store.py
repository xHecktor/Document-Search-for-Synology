"""The layout store of earlier versions, kept in one place so that text snapshots can replace it.

Before 0.39.9 column widths, splitter sizes and a few view choices were kept in
``QSettings('SynologyDocumentSearch', 'Layout')`` (the registry under Windows). Some views still read their
choices there. A text snapshot replaces the store with an empty file of its own for its duration.
"""

from PySide6.QtCore import QSettings

_REPLACEMENT = None


def legacy_layout():
    """The layout store of earlier versions, or the replacement a snapshot installed."""
    if _REPLACEMENT is not None:
        return _REPLACEMENT
    return QSettings('SynologyDocumentSearch', 'Layout')


def replace_legacy_layout(settings):
    """Use ``settings`` instead of the store of earlier versions (``None``: the real store again).

    Returns the previous replacement so that the caller can restore it.
    """
    global _REPLACEMENT
    previous, _REPLACEMENT = _REPLACEMENT, settings
    return previous
