"""One decision for network access and the space required by an app copy."""
from PySide6.QtCore import QObject

from .message_dialog import MessageDialog, StandardButton
from ..formatting import file_size
from ..preview.policy import exceeds, open_limit
from ..transfers import duration_label


class OpenConfirmationTexts(QObject):
    pass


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

    several = len(hits) != 1
    name = hits[0].name if not several else OpenConfirmationTexts.tr("%Ln selected file(s)", "", len(hits))
    if not unknown_sizes:
        size = file_size(total_bytes)
    elif total_bytes:
        #: %1 known size; %n number of files of unknown size.
        size = OpenConfirmationTexts.tr("%1 known, %Ln size(s) unknown", "", unknown_sizes).replace(
            '%1', file_size(total_bytes))
    else:
        size = OpenConfirmationTexts.tr("Size unknown")
    manager = getattr(service, 'transfer_manager', None)
    seconds = []
    if manager and not unknown_sizes:
        for route, (amount, _) in groups.items():
            seconds.append(manager.estimate('nas' if route == 'online' else route, amount))
    duration = ''
    if seconds and all(value is not None for value in seconds):
        #: Appended to the question: %1 estimated duration.
        duration = (OpenConfirmationTexts.tr(", %1", "duration") if home
                    else OpenConfirmationTexts.tr(", external %1", "duration")).replace('%1', duration_label(sum(seconds)))

    # %1 file name or number of files, %2 size, %3 the optional duration.
    if set(groups) == {'smb'}:
        text = (OpenConfirmationTexts.tr("%1 (%2) must be read over the network share%3.", "several files") if several
                else OpenConfirmationTexts.tr("%1 (%2) must be read over the network share%3."))
    else:
        text = (OpenConfirmationTexts.tr("%1 (%2) must be loaded over the network%3.", "several files") if several
                else OpenConfirmationTexts.tr("%1 (%2) must be loaded over the network%3."))
    text = text.replace('%1', name).replace('%2', size).replace('%3', duration)
    if full:
        if space.incoming is None:
            text += '\n' + OpenConfirmationTexts.tr(
                "The file size is unknown. If needed, the least recently used files are deleted.")
        else:
            #: %1 used, %2 maximum size of the app cache, %3 size of the files to delete.
            text += '\n' + OpenConfirmationTexts.tr(
                "The cache is full (%1 of %2). The least recently used files are deleted for it (%3).").replace(
                '%1', file_size(space.used)).replace('%2', file_size(space.maximum)).replace(
                '%3', file_size(space.removable))
    else:
        text += ' ' + OpenConfirmationTexts.tr("Open?")

    caption = (OpenConfirmationTexts.tr("Make space and load") if full
               else OpenConfirmationTexts.tr("Open") if set(groups) == {'smb'}
               else OpenConfirmationTexts.tr("Download and open"))
    buttons = StandardButton.Yes | StandardButton.Cancel
    if file_station and confirm_size and not full and 'online' in groups:
        buttons |= StandardButton.No
    title = (OpenConfirmationTexts.tr("Load file") if full
             else OpenConfirmationTexts.tr("Open file?") if set(groups) == {'smb'}
             else OpenConfirmationTexts.tr("Download and open?"))
    dialog = MessageDialog(window, title, text, buttons, StandardButton.Cancel,
                           captions={StandardButton.Yes: caption,
                                     StandardButton.No: OpenConfirmationTexts.tr("Show in File Station"),
                                     StandardButton.Cancel: OpenConfirmationTexts.tr("Cancel")})
    dialog.open_request = dict(dateien=len(hits), bekannte_bytes=total_bytes,
                               unbekannte_groessen=unknown_sizes, grenzen_mb=limits,
                               grenze_mb=next(iter(limits.values()), None), zwischenspeicher_voll=full)
    try:
        dialog.exec()
        return {StandardButton.Yes: 'open', StandardButton.No: 'file_station'}.get(dialog.chosen, 'cancel')
    finally:
        dialog.deleteLater()
