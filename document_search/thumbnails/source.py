"""Read-only miniature sources. PDF fallback never hydrates a placeholder."""
import os
from pathlib import Path
from ..errors import ConfigurationError,SessionExpired,UserCancelled,SearchError,TransportError
from ..drive.paths import Availability
from ..drive.metadata import ONLINE_ATTRIBUTES
from .cache import decode_image
from .windows import shell_thumbnail
from ..observations import count
from PySide6.QtCore import QObject


class SourceTexts(QObject):
    pass



def _is_pdf(hit):
    return hit.extension.casefold() == 'pdf' or Path(hit.name).suffix.casefold() == '.pdf'


def local_thumbnail(service, hit, path, cancelled):
    if path.availability == Availability.UNKNOWN:
        return None
    if path.availability != Availability.CACHED:
        path, _ = service.resolver.validated(hit.share_path)
    online = path.availability == Availability.ONLINE
    count('windows_thumbnail')
    image = shell_thumbnail(path.path, cache_only=True) if online else shell_thumbnail(path.path)
    if image is not None:
        return image
    if online or not _is_pdf(hit):
        return None
    info = os.lstat(path.path)
    if os.name == 'nt' and not hasattr(info, 'st_file_attributes') or getattr(info, 'st_file_attributes', 0) & ONLINE_ATTRIBUTES:
        return None
    from .pdf import pdf_thumbnail

    count('pdf_renderer')
    return pdf_thumbnail(path.path, cancelled)


def _photos_image(service, hit, cancelled):
    """The miniature of Synology Photos; None if the service has none or cannot be asked."""
    photos_thumbnail = getattr(service, 'photos_thumbnail', None)
    if photos_thumbnail is None:
        return None
    try:
        raw = photos_thumbnail(hit, cancelled)
        image = decode_image(raw) if raw else None
        return None if image is None or image.isNull() else image
    except UserCancelled:
        raise
    except (SearchError, OSError):
        return None


def _nas_miniature(service, hit, cancelled):
    """The miniature of the NAS, never the original; None if it has none."""
    session = service.vault().session()
    if session is None:
        raise SessionExpired()
    client = service.client(session)
    for attempt in range(2):
        try:
            count('nas_thumbnail')
            return client.thumbnail(hit, size='large', cancelled=cancelled)
        except TransportError as error:
            if error.status != 404:
                raise
            from .. import diagnostics

            count('thumbnail_unavailable_404')
            diagnostics.event('thumbnail_unavailable', api='SYNO.Finder.File.Thumbnail', method='get', http_status=404,
                              outcome='placeholder')
            return None
        except SessionExpired:
            if attempt:
                service.vault().invalidate_session(client.session)
                raise
            client.session = service.sessions().recover(session, cancelled)


def load_thumbnail(service,hit,path,stage,cancelled):
    if cancelled.is_set():
        raise UserCancelled()
    if hit.is_dir or not hit.readable:
        return None
    if path and (path.content_available or _is_pdf(hit)):
        return local_thumbnail(service,hit,path,cancelled)
    image = _photos_image(service, hit, cancelled)
    if image is not None:
        return image
    if hit.source == 'photos':
        return None
    if hit.source=='drive':
        if not hit.doc_id.startswith('drive:'):
            raise ConfigurationError(lambda: SourceTexts.tr("Invalid Drive file ID."))
        count('drive_get_thumbnail')
        raw=service.drive_api(cancelled).thumbnail(hit.doc_id[6:])
    else:
        raw = _nas_miniature(service, hit, cancelled)
        if raw is None:
            return None
    if cancelled.is_set():
        raise UserCancelled()
    return decode_image(raw)
