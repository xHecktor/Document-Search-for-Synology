"""Shared OCR decisions. Credentials are collected for the current run only."""
from time import perf_counter

from .kit import DecisionDialog
from .latency import OpenMeasurement
from .pdf_audit_model import protection_label

PROTECTED = 'Übersprungen: geschützt, nicht freigegeben'
CERTIFICATE = 'Übersprungen: Zertifikatsverschlüsselung nicht unterstützt'

OVERLAY = (
    'overlay', 'Textebene darüberlegen',
    ('Seiten bleiben, wie sie sind: gleiche Schärfe, gleiche Dateigröße.', 'Suche findet die Wörter.'),
    ('Der unlesbare Text bleibt unsichtbar erhalten. Kopieren oder Vorlesen in anderen Programmen '
     'liefert den erkannten Text zusammen mit Steuerzeichen.',), True,
)
REPAIR = (
    'repair', 'Zuordnung reparieren',
    ('Texte bleiben kopierbar, Bilder und ursprüngliche Schriften bleiben erhalten.',),
    ('Seiten mit unsicherer Zuordnung bekommen eine zusätzliche Textebene.',), False,
)
FORCE = (
    'force', 'Seiten als Bild neu aufbauen',
    ('Unlesbarer Text wird entfernt, Kopieren liefert nur den erkannten Text.', 'Suche findet die Wörter.'),
    ('Seiten werden zu Bildern: Datei deutlich größer (Beispielhandbuch mit 16 Seiten: 8,9 statt 0,3 MB), Schrift beim Hineinzoomen '
     'weicher, Links und Formularfelder gehen verloren.',),
)


def protected_file(result):
    return result.encrypted or result.restricted or result.signed


def ocr_decision(parent, *, protected=(), unreadable=(0, 0), engine='tesseract',
                 textonly_pdf=True, confirmation='', accept='OCR starten',
                 form_files=0, attachment_files=0, replacing=False, mismatch=(0, 0),
                 repair_recommended=False):
    started = perf_counter()
    files, pages = unreadable
    mismatch_files, mismatch_pages = mismatch
    title = ('Text nicht lesbar' if files else 'Text weicht vom Seitenbild ab' if mismatch_files
             else 'OCR-Auftrag bestätigen')
    intro = ''
    if files:
        subject = (f'1 PDF ({pages} {"Seite" if pages == 1 else "Seiten"}) sieht richtig aus, sein Text lässt sich'
                   if files == 1 else f'{files} PDFs ({pages} Seiten) sehen richtig aus, ihr Text lässt sich')
        intro = (subject + ' aber nicht lesen. Die eingebetteten Schriften haben keine Zuordnung zu Buchstaben: '
                 'Beim Auslesen entstehen nur Steuerzeichen. Die Suche (Universal Search und diese App) '
                 'findet darin nichts, Kopieren liefert Zeichensalat. Die sichtbaren Buchstaben sind selbst '
                 'der kaputte Text, deshalb lässt er sich nicht einfach austauschen.')
    if mismatch_files:
        subject = (f'1 PDF ({mismatch_pages} {"Seite" if mismatch_pages == 1 else "Seiten"}) sieht richtig aus, '
                   'sein Text passt aber nicht zum Seitenbild' if mismatch_files == 1
                   else f'{mismatch_files} PDFs ({mismatch_pages} Seiten) sehen richtig aus, ihr Text passt aber nicht zum Seitenbild')
        paragraph = (subject + ' (falsch zugeordnete Schrift oder fehlerhafte frühere Texterkennung). '
                     'Die Suche findet die sichtbaren Wörter nicht.')
        intro = f'{intro}\n\n{paragraph}' if intro else paragraph
    if not intro:
        intro = confirmation
    dialog = DecisionDialog(title, intro, parent, accept=accept)
    OpenMeasurement(dialog, 'pdf_freigabe', started)
    if files or mismatch_files:
        section = dialog.section('')
        if engine == 'tesseract' and textonly_pdf:
            section.choice('unreadable_action', [
                (*OVERLAY[:4], not repair_recommended),
                (*REPAIR[:4], repair_recommended),
                FORCE,
            ])
        else:
            section.note('Seiten als Bild neu aufbauen')
            section.note('\n'.join([*(f'+ {line}' for line in FORCE[2]), *(f'− {line}' for line in FORCE[3])]))
            section.note('„Textebene darüberlegen“ braucht Tesseract mit reiner Textebene; das ist hier nicht bereit. '
                         'Die Seiten erkennt die gewählte OCR-Engine.', tone='warning')
        if files or mismatch_files:
            affected = 'Nur Seiten mit unlesbarem oder abweichendem Text sind betroffen.' if mismatch_files else 'Nur Seiten mit unlesbarem Text sind betroffen.'
            section.note(affected + ' Lesbare Seiten bleiben unverändert. '
                         'Bei „Original ersetzen“ wird wie immer eine Sicherung angelegt.')
        if confirmation:
            dialog.section('Auftrag und Ablage', confirmation)
    if form_files:
        count = f'{form_files} {"PDF" if form_files == 1 else "PDFs"}'
        section = dialog.section(f'Formularwerte ({count})',
                                 'Formularwerte nicht im Seitentext, Suche findet Eingaben nicht.')
        if replacing:
            section.note('Wähle eine OCR-Kopie, um Formularwerte in die Seite zu übernehmen.')
        else:
            section.check('flatten_forms', 'Formularwerte in die Seite übernehmen')
    if attachment_files and replacing:
        count = f'{attachment_files} {"PDF" if attachment_files == 1 else "PDFs"}'
        section = dialog.section(f'Anhänge ({count})',
                                 'Die App prüft Namen und Inhalt aller Anhänge vor dem Ablegen.')
        section.check('allow_attachment_replace', 'Originale mit eingebetteten Anhängen ersetzen')
    if protected:
        section = dialog.section(f'Geschützt ({len(protected)} PDFs)')
        section.details('Betroffene Dateien', [
            f'{result.path} · {protection_label(result)}' for result in protected
        ])
        supported = [result for result in protected if result.protection != 'certificate']
        if any(result.protection == 'certificate' for result in protected):
            section.note('Zertifikatsverschlüsselung wird übersprungen. Ein PDF-Drucker kann die Seiten neu erzeugen.',
                         tone='warning')
        if any(result.restricted for result in supported):
            section.check('allow_restricted', 'Ich bin berechtigt, die Bearbeitungs-/Kopierbeschränkungen '
                                              'dieser Dateien für OCR aufzuheben.')
        if any(result.signed for result in supported):
            section.check('allow_signed', 'Diese Dateien trotz Signatur/Signaturfeld verarbeiten; Signaturen verlieren '
                                          'ihre Gültigkeit. Beim Ersetzen bleibt eine unveränderte Sicherung.')
        if any(result.encrypted for result in supported):
            section.check('allow_unprotected_output', 'Für diese Dateien ausdrücklich eine unverschlüsselte OCR-Ausgabe '
                                                       'zulassen. Der Quellschutz wird nicht wiederhergestellt.')
        if any(result.protection == 'password' for result in supported):
            section.password('password', 'Öffnungspasswort (nur für diesen Auftrag)')
    return dialog


def permissions_for(result, values):
    if result.protection == 'certificate':
        return {'skip_reason': CERTIFICATE}
    checks = {
        'allow_signed': result.signed,
        'allow_restricted': result.restricted,
        'allow_unprotected_output': result.encrypted,
    }
    if any(needed and not values.get(key, False) for key, needed in checks.items()):
        return {'skip_reason': PROTECTED}
    options = {key: bool(values.get(key, False)) for key in checks}
    if result.protection == 'password':
        options.update(password=values.get('password', ''), ask_password=True)
    return options


def retry_password(parent, path):
    dialog = DecisionDialog('Öffnungspasswort', f'{path}\nDas Öffnungspasswort passt für diese Datei nicht.',
                            parent, accept='Passwort versuchen', reject='Datei überspringen')
    dialog.section('').password('password', 'Öffnungspasswort (nur für diesen Auftrag)')
    accepted = dialog.exec() == dialog.DialogCode.Accepted
    values = dialog.values()
    dialog.deleteLater()
    return values['password'] if accepted else None
