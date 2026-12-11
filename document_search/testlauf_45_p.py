"""Auftrag 45 Teil P5: „Diagnose teilen“ bereinigt standardmäßig.

Der Schritt legt erfundene Fehlereinträge an (Pfad, Freigabe, Datei, Host, Adresse, E-Mail,
zitierter Text), öffnet die Diagnose-Seite und teilt zweimal: ohne Wahl darf keiner dieser
Werte und kein Kontoname im Text stehen, mit „Vollständig teilen“ steht der Pfad drin, danach
ist die Wahl wieder aus. Die Zwischenablage wird wiederhergestellt; der Bericht nennt nur
Anzahlen und Wahrheitswerte, keine Werte.
"""
import re
from datetime import datetime

# Erfundene Werte (Katalog tests/erfunden.txt).
INVENTED = {
    'pfad': r'C:\Users\example\Beispielordner\Muster Rechnung.pdf',
    'freigabe': r'\\nas-test.example\home\Beispiel\Gartenplan.docx',
    'nas_pfad': '/Beispiel/Archiv/Garten',
    'datei': 'Musterliste.xlsx',
    'host': 'nas-test.example',
    'adresse': '192.0.2.44',
    'email': 'erika@example.com',
    'text': 'Urlaub Beispielland',
}
PLACEHOLDERS = ('[Pfad]', '[Datei]', '[Host]', '[Adresse]', '[E-Mail]', '[Text]')


def invented_errors(username=''):
    stamp = datetime.now().astimezone().isoformat()
    reasons = (
        'Datei ' + INVENTED['pfad'] + ' konnte nicht gelesen werden.',
        'Freigabe ' + INVENTED['freigabe'] + ' fehlt; Ordner ' + INVENTED['nas_pfad'] + ' nicht gefunden.',
        'Anhang ' + INVENTED['datei'] + ' auf ' + INVENTED['host'] + ' (' + INVENTED['adresse'] + ') abgelehnt.',
        'Konto ' + INVENTED['email'] + ': Suche „' + INVENTED['text'] + '“ fehlgeschlagen.'
        + (' Benutzer ' + username + '.' if username else ''),
    )
    return [dict(kind='search', exception='SearchError', occurred_at=stamp, area='Testlauf P5',
                 state='Testlauf', reason=reason, http_status=0) for reason in reasons]


def share_diagnosis_step(runner):
    from PySide6.QtWidgets import QApplication
    from . import diagnostics
    from .ui.settings_diagnosis import share_context

    window = runner.window
    config = getattr(window, 'config', None)
    username = getattr(config, 'username', '') or ''
    entries = invented_errors(username)
    diagnostics.RECENT_ERRORS.extend(entries)
    clipboard = QApplication.clipboard()
    before = clipboard.text()
    dialog = window.prepare_settings('diagnosis')
    runner.surface_dialogs.add(dialog)
    dialog.show()
    result = {}

    def ready():
        if 'diagnosis' in dialog._page_errors:
            raise dialog._page_errors['diagnosis']
        if 'diagnosis' not in dialog._built_pages or dialog._frame_pending or not hasattr(dialog, 'refresh_diagnosis'):
            return False
        try:
            dialog.refresh_diagnosis()
            if dialog.diagnosis_share_full.isChecked():
                raise AssertionError('„Vollständig teilen“ ist beim Öffnen gewählt.')
            dialog.diagnosis_share.click()
            cleaned = clipboard.text()
            context = share_context(window, config)
            users = [user for user in context['users'] if len(user) >= 2]
            leaks = sum(1 for value in INVENTED.values() if value.casefold() in cleaned.casefold())
            leaks += sum(1 for user in users if re.search(r'(?<![\w\[])' + re.escape(user) + r'(?![\w\]])', cleaned, re.IGNORECASE))
            missing = [mark for mark in PLACEHOLDERS if mark not in cleaned]
            dialog.diagnosis_share_full.setChecked(True)
            dialog.diagnosis_share.click()
            full = clipboard.text()
            result.update(
                diagnose_bereinigt_lecks=leaks,
                diagnose_platzhalter_fehlen=len(missing),
                diagnose_app_version=cleaned.startswith('App-Version: '),
                diagnose_vollstaendig_mit_pfad=INVENTED['pfad'] in full,
                diagnose_wahl_zurueck=not dialog.diagnosis_share_full.isChecked(),
                diagnose_fehlerzeilen=dialog.errors_table.rowCount(),
            )
            if leaks:
                raise AssertionError(f'Diagnose teilen: {leaks} private Werte im bereinigten Text.')
            if missing:
                raise AssertionError('Diagnose teilen: Platzhalter fehlen: ' + ', '.join(missing))
            if not result['diagnose_vollstaendig_mit_pfad']:
                raise AssertionError('„Vollständig teilen“ enthält den Pfad nicht.')
            if not result['diagnose_wahl_zurueck']:
                raise AssertionError('„Vollständig teilen“ bleibt nach dem Teilen gewählt.')
        finally:
            clipboard.setText(before)
            for entry in entries:
                if entry in diagnostics.RECENT_ERRORS:
                    diagnostics.RECENT_ERRORS.remove(entry)
            dialog.reject()
            window.finish_settings(dialog, dialog.result())
            runner.surface_dialogs.discard(dialog)
        runner.extra.update(result)
        return True

    runner.wait_for(ready, 30)
