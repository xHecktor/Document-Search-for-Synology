"""Measure only Windows file metadata; read, load or pin no file."""
import json
import os
from pathlib import Path
import platform
import stat

PINNED = 0x00080000
UNPINNED = 0x00100000
OFFLINE = 0x00001000
RECALL_ON_OPEN = 0x00040000
RECALL_ON_DATA_ACCESS = 0x00400000
ONLINE = OFFLINE | RECALL_ON_OPEN | RECALL_ON_DATA_ACCESS
LINK_TAGS = {0xA0000003, 0xA000000C}
CLOUD_TAG = 0x9000001A


def erfasse(datei, phase, *, lstat=None):
    """The caller keeps the path local; the returned report contains no identity."""
    try:
        info = (lstat or os.lstat)(datei)
    except OSError:
        return dict(phase=phase, bestanden=False, fehler='Dateimetadaten nicht erreichbar')
    attributes = getattr(info, 'st_file_attributes', None)
    tag = getattr(info, 'st_reparse_tag', 0)
    if type(attributes) is not int:
        return dict(phase=phase, bestanden=False, fehler='Windows-Dateiattribute fehlen')
    if not stat.S_ISREG(getattr(info, 'st_mode', 0)) or tag in LINK_TAGS:
        return dict(phase=phase, bestanden=False, fehler='Keine reguläre Datei oder unzulässige Verknüpfung')
    cloud_tag = bool(tag) and tag & 0xFFFF0FFF == CLOUD_TAG
    if tag and not cloud_tag or attributes & 0x400 and not tag:
        return dict(phase=phase, bestanden=False, fehler='Reparse-Eigenschaft nicht eindeutig zugeordnet')
    online = bool(attributes & ONLINE)
    pinned = bool(attributes & PINNED)
    unpinned = bool(attributes & UNPINNED)
    return dict(phase=phase, bestanden=True, attribute=attributes, attribute_hex=f'0x{attributes:08X}',
                reparse_tag=tag, online=online, lokal_verfuegbar=not online,
                pinned_flag=pinned, unpinned_flag=unpinned,
                pinned_lokal_nach_attributen=pinned and not unpinned and not online,
                widerspruechliche_pin_flags=pinned and unpinned)


def bewerte(samples):
    phases = {row['phase']: row for row in samples}
    expected = ('nur_online', 'lokal_verfuegbar', 'angeheftet')
    valid = all(phases.get(name, {}).get('bestanden') for name in expected)
    if not valid:
        return dict(aussagekraeftig=False, attribute_unterscheidbar=None,
                    empfehlung='Messung vervollständigen; keinen Anheftungsstatus behaupten')
    online, local, pinned = (phases[name] for name in expected)
    plausible = (online['online'] and local['lokal_verfuegbar'] and pinned['lokal_verfuegbar']
                 and not any(row['widerspruechliche_pin_flags'] for row in (online, local, pinned)))
    distinguishable = plausible and not local['pinned_flag'] and pinned['pinned_lokal_nach_attributen']
    return dict(aussagekraeftig=plausible, attribute_unterscheidbar=distinguishable if plausible else None,
                empfehlung=('Attributunterschied in diesem lokalen Versuch beobachtet; manuell prüfen'
                            if distinguishable else 'Rückfallregel prüfen: nachweislich lokale Dateien als Lokal verfügbar zeigen'))


def main():
    if os.name != 'nt':
        print('The real attribute measurement must run locally on Windows.')
        return 2
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    app = QApplication.instance() or QApplication([])
    app.setStyle('Fusion')
    path, _ = QFileDialog.getOpenFileName(None, 'Choose a test file in the configured Synology Drive folder')
    if not path:
        return 1
    if QMessageBox.question(None, 'Confirm Synology Drive',
        'Is this test file definitely in the Synology Drive sync folder? '
        'The measurement reads only file metadata. It opens no contents, '
        'downloads no files and changes no settings.',
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
        return 1
    phases = (
        ('nur_online', 'Set the test file to online-only in Synology Drive. '
                       'Wait until Explorer shows the state. Then click OK.'),
        ('lokal_verfuegbar', 'Make the same file fully available locally by hand, without pinning it permanently. '
                            'Wait for the synchronization. Then click OK.'),
        ('angeheftet', 'For the same file, choose “Always keep on this device” by hand '
                      'or the matching Synology function. Wait until it is finished. Then click OK.'),
    )
    samples = []
    for phase, text in phases:
        answer = QMessageBox.question(None, 'Measure storage state', text,
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Ok:
            return 1
        samples.append(erfasse(path, phase))
    report = dict(werkzeug='09B-Windows-Attributmessung', windows_version=platform.win32_ver(),
                  synology_drive_ordner_vom_benutzer_bestaetigt=True,
                  enthaelt_pfade_namen_ids_oder_zugangsdaten=False,
                  werkzeug_aendert_dateien_oder_synchronisierung=False,
                  zustandswechsel_erfolgen_manuell=True,
                  messungen=samples, auswertung=bewerte(samples),
                  hinweis='Technischer lokaler Versuch. Keine automatische Freigabe der neuen Statussymbole.')
    target, _ = QFileDialog.getSaveFileName(None, 'Save the sanitized metadata report',
        str(Path.home() / 'Downloads' / 'SDS-Speicherattribute.json'), 'JSON (*.json)')
    if not target:
        return 1
    Path(target).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    QMessageBox.information(None, 'Measurement completed',
        'The report contains only file attribute flags and their evaluation. '
        'Filename, path, IDs and contents were not saved.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
