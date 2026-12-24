"""Content limits by actual access route and last measured network location."""
from PySide6.QtCore import QObject
from pathlib import Path

from ..config.settings import MEGABYTE, cap_file_limit
from ..drive.paths import Availability
from ..formatting import file_size
from .reader import MAX_FILE, is_prefix_preview, preview_limit

MAX_DOWNLOAD_BYTES = 2048 * 1024**2


class PreviewPolicyTexts(QObject):
    pass


def preview_acquisition_limit(path):
    return MAX_DOWNLOAD_BYTES if is_prefix_preview(path) else preview_limit(path)


def storage_route(route):
    if route is None:
        return 'online'
    if route.availability == Availability.CACHED or route.content_available:
        return 'local'
    return 'online' if route.is_local else 'smb'


def needs_cache(route):
    return storage_route(route) == 'online' and (route is None or route.availability != Availability.ONLINE)


def smb_size(route, fallback):
    """Reading share metadata does not transfer the document."""
    try:
        return Path(route.path).stat().st_size
    except OSError:
        return fallback


def open_limit(config, access, *, home=False):
    if access == 'smb':
        return config.open_smb_mb if home else config.open_smb_external_mb
    if access == 'online':
        return config.open_download_confirm_mb if home else config.open_online_external_mb
    return None


def exceeds(size, limit):
    return size is None or limit == 0 or (limit is not None and size > limit * MEGABYTE)


def automatic_limit(config, route, *, home=False):
    access = storage_route(route)
    if access == 'local':
        limit = config.preview_local_mb
    elif access == 'smb':
        limit = config.preview_smb_mb if home else config.preview_smb_external_mb
    else:
        limit = config.preview_online_mb if home else config.preview_online_external_mb
    limit = cap_file_limit(limit, open_limit(config, access, home=home))
    return MAX_FILE if limit is None else min(MAX_FILE, limit * MEGABYTE)


def large_notice(size):
    if size is None:
        return PreviewPolicyTexts.tr("File information is available. The file size is unknown. Choose “Load preview” to request a preview.")
    return PreviewPolicyTexts.tr("Large file (%1): choose “Load preview” to request a preview.").replace("%1", file_size(size))
