"""One decision for network access and the space required by an app copy."""
from .message_dialog import MessageDialog, StandardButton
from ..formatting import file_size
from ..preview.policy import exceeds, open_limit
from ..transfers import duration_label


def confirm_remote_open(window, hits, total_bytes, unknown_sizes=0, *, file_station=True,
                        groups=None, space=None, preview=False):
    """Return open/file_station/cancel without acquiring content."""
    service = window.service
    home = getattr(service, 'network_home', False)
    groups = {'online': (total_bytes, unknown_sizes)} if groups is None else groups
    limits = {route: open_limit(window.config, route, home=home) for route in groups}
    confirm_size = not preview and any(
        exceeds(None if unknown else size, limits[route]) for route, (size, unknown) in groups.items()
    )
    full = space is not None and space.needs_confirmation
    if not confirm_size and not full:
        return 'open'

    name = hits[0].name if len(hits) == 1 else f'{len(hits)} gewählte Dateien'
    size = file_size(total_bytes) if not unknown_sizes else (
        f'{file_size(total_bytes)} bekannt, {unknown_sizes} Größen unbekannt'
        if total_bytes else 'Größe unbekannt'
    )
    manager = getattr(service, 'transfer_manager', None)
    seconds = []
    if manager and not unknown_sizes:
        for route, (amount, _) in groups.items():
            seconds.append(manager.estimate('nas' if route == 'online' else route, amount))
    duration = ''
    if seconds and all(value is not None for value in seconds):
        duration = ', ' + ('extern ' if not home else '') + duration_label(sum(seconds))

    verb = 'muss' if len(hits) == 1 else 'müssen'
    if set(groups) == {'smb'}:
        text = f'{name} ({size}) {verb} über die Netzwerkfreigabe gelesen werden{duration}.'
    else:
        text = f'{name} ({size}) {verb} über das Netz geladen werden{duration}.'
    if full:
        if space.incoming is None:
            text += '\nDie Dateigröße ist unbekannt. Bei Bedarf werden die am längsten nicht genutzten Dateien gelöscht.'
        else:
            text += (f'\nDer Zwischenspeicher ist voll ({file_size(space.used)} von {file_size(space.maximum)}). '
                     f'Dafür werden die am längsten nicht genutzten Dateien gelöscht ({file_size(space.removable)}).')
    else:
        text += ' Öffnen?'

    caption = ('Platz schaffen und laden' if full else 'Öffnen' if set(groups) == {'smb'}
               else 'Herunterladen und öffnen')
    buttons = StandardButton.Yes | StandardButton.Cancel
    if file_station and confirm_size and not full and 'online' in groups:
        buttons |= StandardButton.No
    title = ('Datei laden' if full else 'Datei öffnen?' if set(groups) == {'smb'}
             else 'Herunterladen und öffnen?')
    dialog = MessageDialog(window, title, text, buttons, StandardButton.Cancel,
                           captions={StandardButton.Yes: caption, StandardButton.No: 'In File Station zeigen',
                                     StandardButton.Cancel: 'Abbrechen'})
    dialog.open_request = dict(dateien=len(hits), bekannte_bytes=total_bytes,
                               unbekannte_groessen=unknown_sizes, grenzen_mb=limits,
                               grenze_mb=next(iter(limits.values()), None), zwischenspeicher_voll=full)
    try:
        dialog.exec()
        return {StandardButton.Yes: 'open', StandardButton.No: 'file_station'}.get(dialog.chosen, 'cancel')
    finally:
        dialog.deleteLater()
