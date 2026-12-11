"""Job options validated against OCRmyPDF 17.13, never silently applied to ABBYY."""
from ..errors import ConfigurationError


def command_options(config,tools,mode):
    flags=[];notes=[]
    if tools.engine=='abbyy':return (),('Bildverarbeitung legt die Hot-Folder-Aufgabe fest.',)
    if config.ocr_rotate_pages:
        if tools.orientation_ready:flags.append('--rotate-pages')
        else:notes.append('Modell für Ausrichtung fehlt; Verarbeitung ohne automatische Drehung.')
    if config.ocr_deskew:
        if mode=='redo':notes.append('Schräglage korrigieren wird im Modus OCR-Textebene erneuern nicht angewendet.')
        else:flags.append('--deskew')
    if config.ocr_pdfa and not tools.ghostscript_ready:
        raise ConfigurationError('PDF/A benötigt funktionsgeprüftes Ghostscript. Unter Programme prüfen oder PDF/A abwählen.')
    return (*flags,'--output-type','pdfa' if config.ocr_pdfa else 'pdf'),tuple(notes)


def summary(config,engine=None):
    if (engine or config.ocr_engine)=='abbyy':return 'Bildverarbeitung legt die Hot-Folder-Aufgabe fest'
    return ' · '.join(label+(' an' if value else ' aus') for label,value in
        (('Ausrichtung',config.ocr_rotate_pages),('Schräglage',config.ocr_deskew),('PDF/A',config.ocr_pdfa)))


def mode_help(mode):
    return {
        'auto':'Markierte Seiten ergänzen: Nur markierte Bildseiten ohne verwertbaren Text erkennen. Vorhandene digitale Texte bleiben erhalten. Vollständig durchsuchbare Dateien werden übersprungen.',
        'missing':'Fehlende Textebene ergänzen. Für teilweise durchsuchbare Dateien „Passend je Datei“ oder „Fehlende Textstellen ergänzen“ wählen.',
        'mixed':'Nur fehlende Texte auf Bildseiten ergänzen. Bestehende digitale Texte bleiben erhalten.',
        'redo':'Der schonende Redo-Modus erneuert vorhandene OCR. Digitale Texte und Vektoren werden nicht absichtlich gerastert. Ergebnis prüfen; bei Originalersatz wird eine unveränderte Sicherung angelegt.'
    }.get(mode,'')
