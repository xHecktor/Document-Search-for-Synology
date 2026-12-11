"""Single source for keyboard bindings, menu captions and the shortcut window."""
from dataclasses import dataclass
from PySide6.QtGui import QKeySequence

@dataclass(frozen=True)
class Shortcut:
    area:str
    keys:tuple
    effect:str

CATALOG={
 'help':Shortcut('Suche',('F1',),'Suchhilfe'),
 'search_focus':Shortcut('Suche',('Ctrl+F',),'Suchfeld fokussieren'),
 'search':Shortcut('Suche',('F5',),'Suchen / Suche aktualisieren'),
 'save':Shortcut('Suche',('Ctrl+S',),'Aktuelle Suche speichern'),
 'filters':Shortcut('Suche',('Ctrl+Shift+F',),'Trefferfilter ein-/ausblenden'),
 'add_filter':Shortcut('Suche',('Ctrl+Shift+N',),'Suchfilter hinzufügen'),
 'history':Shortcut('Suche',('F4','Alt+Down'),'Letzte Suchen'),
 'open':Shortcut('Treffer',('Return','Enter'),'Datei öffnen'),
 'folder':Shortcut('Treffer',('Alt+Return',),'Ordner öffnen'),
 'copy':Shortcut('Treffer',('Ctrl+C',),'Vollständigen Pfad oder markierten Text kopieren'),
 'all':Shortcut('Treffer',('Ctrl+A',),'Alle Treffer auswählen'),
 'preview':Shortcut('Vorschau',('F8',),'Vorschau ein-/ausblenden'),
 'detach':Shortcut('Vorschau',('Ctrl+Shift+P',),'Vorschau im eigenen Fenster'),
 'find':Shortcut('Vorschau',('Ctrl+F',),'Im Dokument suchen (Fokus in der Vorschau)'),
 'next_match':Shortcut('Vorschau',('F3',),'Nächste Fundstelle'),
 'previous_match':Shortcut('Vorschau',('Shift+F3',),'Vorherige Fundstelle'),
 'zoom_in':Shortcut('Vorschau',('Ctrl++','Ctrl+=',),'Vergrößern'),
 'zoom_out':Shortcut('Vorschau',('Ctrl+-',),'Verkleinern'),
 'fit':Shortcut('Vorschau',('Ctrl+0',),'Ganze Seite / Bild einpassen'),
 'previous_page':Shortcut('Vorschau',('PgUp',),'Vorherige PDF-Seite (Einzelseitenmodus)'),
 'next_page':Shortcut('Vorschau',('PgDown',),'Nächste PDF-Seite (Einzelseitenmodus)'),
 'audit':Shortcut('PDF-Prüfung',('Ctrl+Shift+O',),'PDF-Prüfung und OCR öffnen'),
 'mark':Shortcut('PDF-Prüfung',('Space',),'Gewählte PDFs für OCR markieren'),
 'settings':Shortcut('Allgemein',('Ctrl+,',),'Einstellungen'),
 'focus':Shortcut('Allgemein',('F6',),'Bereich wechseln'),
 'escape':Shortcut('Allgemein',('Escape',),'Suchhilfe / Anpassmodus schließen, sonst Suche abbrechen'),
 'close':Shortcut('Allgemein',('Alt+F4',),'Fenster schließen'),
}

def keys(name):return CATALOG[name].keys

def key(name):return keys(name)[0]

def matches(name,event):
    sequence=QKeySequence(event.keyCombination())
    return any(sequence==QKeySequence(value) for value in keys(name))
