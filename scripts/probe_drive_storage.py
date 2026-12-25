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


def record(path, phase, *, lstat=None):
    """The caller keeps the path local; the returned report contains no identity."""
    try:
        info = (lstat or os.lstat)(path)
    except OSError:
        return dict(phase=phase, passed=False, error='File metadata not reachable')
    attributes = getattr(info, 'st_file_attributes', None)
    tag = getattr(info, 'st_reparse_tag', 0)
    if type(attributes) is not int:
        return dict(phase=phase, passed=False, error='Windows file attributes missing')
    if not stat.S_ISREG(getattr(info, 'st_mode', 0)) or tag in LINK_TAGS:
        return dict(phase=phase, passed=False, error='Not a regular file, or a link that is not allowed')
    cloud_tag = bool(tag) and tag & 0xFFFF0FFF == CLOUD_TAG
    if tag and not cloud_tag or attributes & 0x400 and not tag:
        return dict(phase=phase, passed=False, error='Reparse property not assigned clearly')
    online = bool(attributes & ONLINE)
    pinned = bool(attributes & PINNED)
    unpinned = bool(attributes & UNPINNED)
    return dict(phase=phase, passed=True, attributes=attributes, attributes_hex=f'0x{attributes:08X}',
                reparse_tag=tag, online=online, locally_available=not online,
                pinned_flag=pinned, unpinned_flag=unpinned,
                pinned_local_by_attributes=pinned and not unpinned and not online,
                contradictory_pin_flags=pinned and unpinned)


def evaluate(samples):
    phases = {row['phase']: row for row in samples}
    expected = ('online_only', 'locally_available', 'pinned')
    valid = all(phases.get(name, {}).get('passed') for name in expected)
    if not valid:
        return dict(meaningful=False, attributes_distinguishable=None,
                    recommendation='Complete the measurement; claim no pin state')
    online, local, pinned = (phases[name] for name in expected)
    plausible = (online['online'] and local['locally_available'] and pinned['locally_available']
                 and not any(row['contradictory_pin_flags'] for row in (online, local, pinned)))
    distinguishable = plausible and not local['pinned_flag'] and pinned['pinned_local_by_attributes']
    return dict(meaningful=plausible, attributes_distinguishable=distinguishable if plausible else None,
                recommendation=('Attribute difference observed in this local test; check by hand'
                            if distinguishable else 'Check the fallback rule: show files proven to be local as available locally'))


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
        ('online_only', 'Set the test file to online-only in Synology Drive. '
                       'Wait until Explorer shows the state. Then click OK.'),
        ('locally_available', 'Make the same file fully available locally by hand, without pinning it permanently. '
                            'Wait for the synchronization. Then click OK.'),
        ('pinned', 'For the same file, choose “Always keep on this device” by hand '
                      'or the matching Synology function. Wait until it is finished. Then click OK.'),
    )
    samples = []
    for phase, text in phases:
        answer = QMessageBox.question(None, 'Measure storage state', text,
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Ok:
            return 1
        samples.append(record(path, phase))
    report = dict(tool='Windows attribute measurement', windows_version=platform.win32_ver(),
                  synology_drive_folder_confirmed_by_user=True,
                  contains_paths_names_ids_or_credentials=False,
                  tool_changes_files_or_sync=False,
                  state_changes_are_manual=True,
                  measurements=samples, evaluation=evaluate(samples),
                  note='Technical local test. No automatic approval of the new status icons.')
    target, _ = QFileDialog.getSaveFileName(None, 'Save the sanitized metadata report',
        str(Path.home() / 'Downloads' / 'SDS-storage-attributes.json'), 'JSON (*.json)')
    if not target:
        return 1
    Path(target).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    QMessageBox.information(None, 'Measurement completed',
        'The report contains only file attribute flags and their evaluation. '
        'Filename, path, IDs and contents were not saved.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
