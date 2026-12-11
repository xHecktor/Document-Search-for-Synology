"""One backup policy for in-app and external OCR replacements."""
from ..ocr.recycle import availability

def backup_description(paths, probe=None):
    paths=tuple(paths)
    if not paths:return 'Sicherung: Papierkorb, sonst Sicherungsdatei neben dem Original'
    trash=sum((probe or availability)(path)[0] for path in paths)
    if trash==len(paths):return 'Sicherung: Papierkorb'
    if not trash:return 'Sicherung: Sicherungsdatei neben dem Original'
    return f'Sicherung: {trash} in den Papierkorb, {len(paths)-trash} als Sicherungsdatei'


def show_backup_description(label, paths, cache):
    from .deferred import submit

    paths = tuple(paths)
    if getattr(label, '_backup_paths', None) == paths:
        return
    label._backup_paths = paths
    if not paths:
        label.setText(backup_description(()))
        return
    label.setText('Sicherung: wird geprüft …')

    def present(text):
        if label._backup_paths is paths:
            label.setText(text)

    submit(label, 'ocr_backup_check',
           lambda _: backup_description(paths, cache.availability), present,
           lambda _: present('Sicherung: Papierkorb konnte nicht geprüft werden.'))
