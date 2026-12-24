"""Single source for keyboard bindings, menu captions and the shortcut window."""
from dataclasses import dataclass
from PySide6.QtCore import QObject
from PySide6.QtGui import QKeySequence


class ShortcutTexts(QObject):
    pass


# Area keys of the shortcut window and their captions.
AREAS={
 'search':lambda: ShortcutTexts.tr("Search"),
 'hits':lambda: ShortcutTexts.tr("Results"),
 'preview':lambda: ShortcutTexts.tr("Preview"),
 'pdf_audit':lambda: ShortcutTexts.tr("PDF check"),
 'general':lambda: ShortcutTexts.tr("General"),
}


@dataclass(frozen=True)
class Shortcut:
    area:str
    keys:tuple
    text:object

    @property
    def effect(self):
        """Effect in the interface language."""
        return self.text()


def area_name(key):
    return AREAS[key]()


def key_caption(keys):
    """Keys as the shortcut window shows them, with translated key names."""
    caption=' / '.join(keys)
    #: Key names on the keyboard, as printed on German keyboards in the German catalog.
    for name,text in (('Ctrl',ShortcutTexts.tr("Ctrl","key")),('Shift',ShortcutTexts.tr("Shift","key")),
                      ('PgUp',ShortcutTexts.tr("PgUp","key")),('PgDown',ShortcutTexts.tr("PgDown","key"))):
        caption=caption.replace(name,text)
    return caption

CATALOG={
 'help':Shortcut('search',('F1',),lambda: ShortcutTexts.tr("Search help")),
 'search_focus':Shortcut('search',('Ctrl+F',),lambda: ShortcutTexts.tr("Focus the search field")),
 'search':Shortcut('search',('F5',),lambda: ShortcutTexts.tr("Search / refresh search")),
 'save':Shortcut('search',('Ctrl+S',),lambda: ShortcutTexts.tr("Save the current search")),
 'filters':Shortcut('search',('Ctrl+Shift+F',),lambda: ShortcutTexts.tr("Show/hide result filters")),
 'add_filter':Shortcut('search',('Ctrl+Shift+N',),lambda: ShortcutTexts.tr("Add search filter")),
 'history':Shortcut('search',('F4','Alt+Down'),lambda: ShortcutTexts.tr("Recent searches")),
 'open':Shortcut('hits',('Return','Enter'),lambda: ShortcutTexts.tr("Open file")),
 'folder':Shortcut('hits',('Alt+Return',),lambda: ShortcutTexts.tr("Open folder")),
 'copy':Shortcut('hits',('Ctrl+C',),lambda: ShortcutTexts.tr("Copy full path or selected text")),
 'all':Shortcut('hits',('Ctrl+A',),lambda: ShortcutTexts.tr("Select all results")),
 'preview':Shortcut('preview',('F8',),lambda: ShortcutTexts.tr("Show/hide preview")),
 'detach':Shortcut('preview',('Ctrl+Shift+P',),lambda: ShortcutTexts.tr("Preview in its own window")),
 'find':Shortcut('preview',('Ctrl+F',),lambda: ShortcutTexts.tr("Find in document (focus in the preview)")),
 'next_match':Shortcut('preview',('F3',),lambda: ShortcutTexts.tr("Next match")),
 'previous_match':Shortcut('preview',('Shift+F3',),lambda: ShortcutTexts.tr("Previous match")),
 'zoom_in':Shortcut('preview',('Ctrl++','Ctrl+=',),lambda: ShortcutTexts.tr("Zoom in")),
 'zoom_out':Shortcut('preview',('Ctrl+-',),lambda: ShortcutTexts.tr("Zoom out")),
 'fit':Shortcut('preview',('Ctrl+0',),lambda: ShortcutTexts.tr("Fit whole page / image")),
 'previous_page':Shortcut('preview',('PgUp',),lambda: ShortcutTexts.tr("Previous PDF page (single page mode)")),
 'next_page':Shortcut('preview',('PgDown',),lambda: ShortcutTexts.tr("Next PDF page (single page mode)")),
 'audit':Shortcut('pdf_audit',('Ctrl+Shift+O',),lambda: ShortcutTexts.tr("Open PDF check and OCR")),
 'mark':Shortcut('pdf_audit',('Space',),lambda: ShortcutTexts.tr("Mark selected PDFs for OCR")),
 'settings':Shortcut('general',('Ctrl+,',),lambda: ShortcutTexts.tr("Settings")),
 'focus':Shortcut('general',('F6',),lambda: ShortcutTexts.tr("Switch area")),
 'escape':Shortcut('general',('Escape',),lambda: ShortcutTexts.tr("Close search help / adjust mode, otherwise cancel search")),
 'close':Shortcut('general',('Alt+F4',),lambda: ShortcutTexts.tr("Close window")),
}

def keys(name):return CATALOG[name].keys

def key(name):return keys(name)[0]

def matches(name,event):
    sequence=QKeySequence(event.keyCombination())
    return any(sequence==QKeySequence(value) for value in keys(name))
