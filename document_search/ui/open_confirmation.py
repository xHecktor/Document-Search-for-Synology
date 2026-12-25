"""One decision for network access and the space required by an app copy."""
from PySide6.QtCore import QObject

from .message_dialog import MessageDialog, StandardButton
from ..formatting import file_size
from ..preview.policy import exceeds, open_limit
from ..transfers import duration_label


class OpenConfirmationTexts(QObject):
    pass


def estimate(service, groups, unknown_sizes, home):
    """Appended to the question; empty without a measured speed for every way."""
    manager = getattr(service, 'transfer_manager', None)
    if not manager or unknown_sizes:
        return ''
    seconds = [manager.estimate('nas' if route == 'online' else route, amount) for route, (amount, _) in groups.items()]
    if not seconds or None in seconds:
        return ''
    #: Appended to the question: %1 estimated duration.
    return (OpenConfirmationTexts.tr(", %1", "duration") if home
            else OpenConfirmationTexts.tr(", external %1", "duration")).replace('%1', duration_label(sum(seconds)))


def size_text(total_bytes, unknown_sizes):
    if not unknown_sizes:
        return file_size(total_bytes)
    if total_bytes:
        #: %1 known size; %n number of files of unknown size.
        return OpenConfirmationTexts.tr("%1 known, %Ln size(s) unknown", "", unknown_sizes).replace(
            '%1', file_size(total_bytes))
    return OpenConfirmationTexts.tr("Size unknown")


def question(hits, total_bytes, unknown_sizes, duration, *, smb):
    several = len(hits) != 1
    name = hits[0].name if not several else OpenConfirmationTexts.tr("%Ln selected file(s)", "", len(hits))
    # %1 file name or number of files, %2 size, %3 the optional duration.
    if smb:
        text = (OpenConfirmationTexts.tr("%1 (%2) must be read over the network share%3.", "several files") if several
                else OpenConfirmationTexts.tr("%1 (%2) must be read over the network share%3."))
    else:
        text = (OpenConfirmationTexts.tr("%1 (%2) must be loaded over the network%3.", "several files") if several
                else OpenConfirmationTexts.tr("%1 (%2) must be loaded over the network%3."))
    return text.replace('%1', name).replace('%2', size_text(total_bytes, unknown_sizes)).replace('%3', duration)


def space_note(space):
    if space.incoming is None:
        return OpenConfirmationTexts.tr(
            "The file size is unknown. If needed, the least recently used files are deleted.")
    #: %1 used, %2 maximum size of the app cache, %3 size of the files to delete.
    return OpenConfirmationTexts.tr(
        "The cache is full (%1 of %2). The least recently used files are deleted for it (%3).").replace(
        '%1', file_size(space.used)).replace('%2', file_size(space.maximum)).replace(
        '%3', file_size(space.removable))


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

    text = question(hits, total_bytes, unknown_sizes, estimate(service, groups, unknown_sizes, home),
                    smb=set(groups) == {'smb'})
    text += '\n' + space_note(space) if full else ' ' + OpenConfirmationTexts.tr("Open?")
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
    dialog.open_request = dict(files=len(hits), known_bytes=total_bytes,
                               unknown_sizes=unknown_sizes, limits_mb=limits,
                               limit_mb=next(iter(limits.values()), None), cache_full=full)
    try:
        dialog.exec()
        return {StandardButton.Yes: 'open', StandardButton.No: 'file_station'}.get(dialog.chosen, 'cancel')
    finally:
        dialog.deleteLater()
