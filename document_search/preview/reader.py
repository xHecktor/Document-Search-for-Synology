"""Bounded read-only previews of a selected local file; never build an index."""

from dataclasses import dataclass
import codecs
import io
import os
from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET

from ..errors import ConfigurationError, UserCancelled
from ..formatting import file_size, number
from ..drive.metadata import ONLINE_ATTRIBUTES
from ..transfer_progress import report
from .access import identity
from .office import find_office, convert_pdf
from PySide6.QtCore import QObject


class ReaderTexts(QObject):
    pass


MAX_FILE = 500 * 1024 * 1024
MAX_TEXT = 2_000_000
TEXT_PROBE_BYTES = 64 * 1024
TEXT_TYPES = {".txt", ".md", ".csv", ".tsv", ".log", ".json", ".xml", ".html", ".htm", ".py", ".ini", ".yaml", ".yml"}
OFFICE_TYPES = {".docx", ".odt", ".xlsx", ".ods", ".pptx", ".odp", ".doc", ".xls", ".ppt", ".rtf"}
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}

VIDEO_TYPES = {".mp4", ".mov", ".mkv", ".avi", ".wmv", ".webm", ".m4v"}
FULL_TYPES = {".pdf"} | OFFICE_TYPES | IMAGE_TYPES


def is_prefix_preview(path):
    return Path(path).suffix.casefold() not in FULL_TYPES | VIDEO_TYPES


def text_encoding(data, *, truncated=False):
    if b'\0' in data:
        return None
    for encoding in ('utf-8-sig', 'cp1252'):
        try:
            codecs.getincrementaldecoder(encoding)().decode(data, final=not truncated)
            return encoding
        except UnicodeDecodeError:
            continue
    return None


def text_prefix_notice(total):
    return (ReaderTexts.tr("Start of the file (%1 MB of %2)").replace("%2", file_size(total))
            .replace("%1", number(MAX_TEXT // 1_000_000)))


def text_prefix_preview(data, total, path):
    extension = Path(path).suffix.casefold()
    truncated = len(data) < total
    if extension in TEXT_TYPES and data.startswith((b'\xff\xfe', b'\xfe\xff')):
        encoding = 'utf-16'
    else:
        if extension in TEXT_TYPES and b'\0' in data:
            raise ConfigurationError(lambda: ReaderTexts.tr("The file contains binary data and cannot be shown as text."))
        sample = data[:TEXT_PROBE_BYTES]
        encoding = text_encoding(sample, truncated=total > len(sample))
    if encoding is None:
        return Preview('message', ReaderTexts.tr("No preview for this file type"))
    try:
        text = codecs.getincrementaldecoder(encoding)().decode(data, final=not truncated)
    except UnicodeDecodeError:
        if encoding != 'utf-8-sig':
            return Preview('message', ReaderTexts.tr("No preview for this file type"))
        try:
            text = data.decode('cp1252')
        except UnicodeDecodeError:
            return Preview('message', ReaderTexts.tr("No preview for this file type"))
    if '\0' in text:
        if extension in TEXT_TYPES:
            raise ConfigurationError(lambda: ReaderTexts.tr("The file contains binary data and cannot be shown as text."))
        return Preview('message', ReaderTexts.tr("No preview for this file type"))
    notice = text_prefix_notice(total) if truncated else ""
    if extension in {'.csv', '.tsv'}:
        from .tabular import parse_table
        return Preview('table', parse_table(data, delimiter='\t' if extension == '.tsv' else None), notice)
    return Preview('text', text, notice)


@dataclass(frozen=True)
class Preview:
    kind: str
    content: object
    notice: str = ""
    online: bool = False
    mapping_notice: str = ""
    size: int | None = None
    transfer_route: str | None = None
    awaiting_pages: bool = False
    requires_download: bool = False


def preview_limit(path):
    extension = Path(path).suffix.casefold()
    if extension in VIDEO_TYPES:
        raise ConfigurationError(lambda: ReaderTexts.tr("No preview is available for this file type. The file can be opened externally."))
    return MAX_FILE


def _read_open(source, info, cancelled, *, limit, prefix, sniff, online):
    """Read an open file and check that it is still the one of ``info``; returns the bytes and the full size."""
    before = os.fstat(source.fileno())
    if not online and getattr(before, "st_file_attributes", 0) & ONLINE_ATTRIBUTES:
        raise ConfigurationError(lambda: ReaderTexts.tr("The file is now only available online. Request the preview explicitly."))
    if identity(before) != identity(info):
        raise ConfigurationError(lambda: ReaderTexts.tr("The file was changed. Request the preview again."))
    chunks, size = [], 0
    wanted = min(MAX_TEXT, before.st_size) if prefix else before.st_size
    report('reading', 0, wanted)
    while True:
        if cancelled.is_set():
            raise UserCancelled()
        remaining = wanted - size if prefix else limit + 1 - size
        if remaining <= 0:
            break
        block = source.read(min(TEXT_PROBE_BYTES, remaining))
        if not block:
            break
        chunks.append(block)
        size += len(block)
        report('reading', size, wanted)
        if sniff and size == len(block) and not text_encoding(block, truncated=size < before.st_size):
            wanted = size
            break
        if not prefix and size > limit:
            raise ConfigurationError(lambda: ReaderTexts.tr("The file is too large for the preview."))
    if identity(os.fstat(source.fileno())) != identity(before) or size != wanted:
        raise ConfigurationError(lambda: ReaderTexts.tr("The file was changed while it was provided. Select it again."))
    return b"".join(chunks), before.st_size


def read_document_bytes(path, cancelled, *, online_permission=None, max_bytes=None, allow_missing=False, prefix=False):
    """Only a single-use permission can bypass the automatic placeholder guard."""
    if cancelled.is_set():
        raise UserCancelled()
    preview_limit(path)  # Validate the extension independently of the access limit.
    limit = max_bytes if max_bytes is not None else preview_limit(path)
    try:
        info = online_permission.consume(path) if online_permission else os.stat(path)
        if not online_permission and getattr(info, "st_file_attributes", 0) & ONLINE_ATTRIBUTES:
            raise ConfigurationError(lambda: ReaderTexts.tr("Online file: request the full preview explicitly."))
        if not prefix and info.st_size > limit:
            raise ConfigurationError(lambda: ReaderTexts.tr("The file exceeds the technical preview limit of 500 MB."))
        if cancelled.is_set():
            raise UserCancelled()
        with open(path, "rb") as source:
            data, total = _read_open(source, info, cancelled, limit=limit, prefix=prefix, online=bool(online_permission),
                                     sniff=prefix and Path(path).suffix.casefold() not in TEXT_TYPES)
        if online_permission:
            online_permission.request.check(path)
        if cancelled.is_set():
            raise UserCancelled()
        return (data, total) if prefix else data
    except FileNotFoundError:
        if allow_missing:
            raise
        raise ConfigurationError(lambda: ReaderTexts.tr("The file was not found. Check the Synology Drive synchronization.")) from None
    except PermissionError:
        raise ConfigurationError(lambda: ReaderTexts.tr("No permission to read the file. Check Windows and Synology Drive access.")) from None
    except OSError:
        raise ConfigurationError(lambda: ReaderTexts.tr("The file could not be provided. Check that Synology Drive is running, the NAS is reachable and synchronization works.")) from None


def office_text(data,extension):
    """Bounded text extraction before a slow layout conversion; never run macros."""
    if extension not in {'.docx','.odt','.xlsx','.ods','.pptx','.odp'}:return ''
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names=[name for name in archive.namelist() if name in ('word/document.xml','content.xml','xl/sharedStrings.xml') or extension=='.pptx' and name.startswith('ppt/slides/slide') and name.endswith('.xml')]
            total=0;parts=[]
            for name in names:
                member=archive.getinfo(name);total+=member.file_size
                if total>MAX_TEXT or member.flag_bits&1:return ''
                xml=archive.read(member)
                if b'<!DOCTYPE' in xml.upper() or b'<!ENTITY' in xml.upper():return ''
                root=ET.fromstring(xml)
                parts.extend(''.join(element.itertext()) for element in root.iter() if element.tag.rsplit('}',1)[-1] in {'p','h','si'})
            return '\n\n'.join(parts)[:MAX_TEXT]
    except (OSError,ValueError,KeyError,zipfile.BadZipFile,ET.ParseError):return ''


def _document_text(data, name):
    """The paragraphs of a document without the program that lays it out."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        member = archive.getinfo(name)
        if member.file_size > MAX_TEXT or member.flag_bits & 1:
            raise ConfigurationError(lambda: ReaderTexts.tr("The document text is too large or encrypted."))
        with archive.open(member) as source:
            xml = source.read(MAX_TEXT + 1)
    xml = xml.decode("utf-8-sig")
    if len(xml) > MAX_TEXT or "<!DOCTYPE" in xml.upper() or "<!ENTITY" in xml.upper():
        raise ConfigurationError(lambda: ReaderTexts.tr("The document text cannot be shown safely."))
    paragraphs = ["".join(element.itertext()) for element in ET.fromstring(xml).iter()
                  if element.tag.rsplit("}", 1)[-1] in {"p", "h"}]
    return Preview("text", "\n\n".join(paragraphs)[:MAX_TEXT],
                   ReaderTexts.tr("Text preview · Install LibreOffice in the settings for the full Office layout."))


def read_preview(path, cancelled, *, office_executable="", online_permission=None, max_bytes=None, text_ready=None, original_size=None):
    if cancelled.is_set():
        raise UserCancelled()
    extension = Path(path).suffix.casefold()
    try:
        if is_prefix_preview(path):
            data, total = read_document_bytes(path, cancelled, online_permission=online_permission, prefix=True)
            return text_prefix_preview(data, total if original_size is None else original_size, path)
        data = read_document_bytes(path, cancelled, online_permission=online_permission, max_bytes=max_bytes)
        if cancelled.is_set():
            raise UserCancelled()
        if extension in IMAGE_TYPES:
            return image_preview(data, cancelled)
        if extension == ".pdf":
            if not data.startswith(b"%PDF-"):
                raise ConfigurationError(lambda: ReaderTexts.tr("The file contains no valid PDF document."))
            return Preview("pdf", data)
        if extension in OFFICE_TYPES:
            if text_ready is not None:
                text=office_text(data,extension)
                if text:text_ready(Preview('text', text, awaiting_pages=True))
            executable = find_office(office_executable)
            if executable:
                return Preview("pdf", convert_pdf(data, extension, executable, cancelled))
            if extension not in {".docx", ".odt"}:
                raise ConfigurationError(lambda: ReaderTexts.tr("For the Office layout preview, install LibreOffice under Settings → Program and updates."))
        if extension in {".docx", ".odt"}:
            return _document_text(data, "word/document.xml" if extension == ".docx" else "content.xml")
    except (OSError, ValueError, UnicodeError, zipfile.BadZipFile, KeyError, ET.ParseError, RuntimeError):
        raise ConfigurationError(lambda: ReaderTexts.tr("The file cannot be read, is encrypted or contains no supported document.")) from None


def image_preview(data, cancelled, *, notice=""):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt
    from PySide6.QtGui import QImageReader
    if cancelled.is_set():
        raise UserCancelled()
    if len(data) > MAX_FILE:
        raise ConfigurationError(lambda: ReaderTexts.tr("The image file is too large for the preview."))
    buffer = QBuffer(); buffer.setData(QByteArray(data)); buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setAutoTransform(True)
    reader.setAllocationLimit(128)
    size = reader.size()
    if not size.isValid() or size.width() * size.height() > 200_000_000:
        raise ConfigurationError(lambda: ReaderTexts.tr("The image dimensions are invalid or exceed the safe limit of 200 megapixels."))
    if size.width() > 2048 or size.height() > 2048:
        reader.setScaledSize(size.scaled(QSize(2048, 2048), Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    buffer.close()
    if image.isNull():
        raise ConfigurationError(lambda: ReaderTexts.tr("The image format could not be read."))
    if cancelled.is_set():
        raise UserCancelled()
    return Preview("image", image, notice)
