"""Read-only all-page inspection; persist counts/page numbers, never extracted text."""

from dataclasses import asdict, dataclass, replace
import io
import logging
from pathlib import Path
from .keys import PROTECTIONS, stored_note, stored_reason
from .readability import MIN_TEXT_CHARACTERS, UNREADABLE_FRACTION, unusable_character, unusable_fraction

MAX_BYTES = 128 * 1024 * 1024
MAX_PAGES = 10000
ALGORITHM = 8
SCAN_IMAGE_FRACTION = 0.80
SCAN_TEXT_LIMIT = 200


@dataclass(frozen=True)
class PdfResult:
    path: str
    status: str
    pages: int = 0
    no_text: tuple = ()
    sparse: tuple = ()
    image_pages: tuple = ()
    reason: str = ""
    cached: bool = False
    signed: bool = False
    protection: str = "none"
    encrypted: bool = False
    restricted: bool = False
    writable: bool = True
    unreadable: tuple = ()
    scant_scan: tuple = ()
    graphics: tuple = ()
    attachments: bool = False
    form_pages: tuple = ()
    large_pages: tuple = ()
    unsupported: str = ""
    text_page: int = 0
    suspicious_page: int = 0
    identity: str = ""
    compared: bool = False
    comparison_note: str = ""
    mismatch: tuple = ()
    image_text: tuple = ()

    @property
    def suspected_scan(self):
        return bool(self.scant_scan or set(self.no_text) & set(self.image_pages))

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, value):
        fields = set(cls.__dataclass_fields__)
        if not isinstance(value, dict) or set(value) - fields:
            raise ValueError("Invalid PDF result")
        result = cls(**value)
        # Results saved before 0.46.2 hold German reason and note texts.
        result = replace(result, reason=stored_reason(result.reason), comparison_note=stored_note(result.comparison_note))
        if (
            result.status not in {"text", "partial", "none", "uncheckable", "unreadable", "mismatch"}
            or type(result.pages) is not int
            or not 0 <= result.pages <= MAX_PAGES
        ):
            raise ValueError("Invalid PDF status")
        for key in ("no_text", "sparse", "image_pages", "unreadable", "scant_scan", "graphics",
                    "form_pages", "large_pages", "mismatch", "image_text"):
            if not isinstance(getattr(result, key), (list, tuple)) or any(
                type(p) is not int or not 1 <= p <= result.pages
                for p in getattr(result, key)
            ):
                raise ValueError("Invalid PDF pages")
        if (
            not isinstance(result.path, str)
            or not isinstance(result.reason, str)
            or len(result.reason) > 512
            or not isinstance(result.identity, str) or len(result.identity) > 160
            or not isinstance(result.comparison_note, str) or len(result.comparison_note) > 512
            or any(type(val) is not int or not 0 <= val <= result.pages
                   for val in (result.text_page, result.suspicious_page))
        ):
            raise ValueError("Invalid PDF metadata")
        if (result.protection not in PROTECTIONS or result.unsupported not in {'', 'xfa', 'collection'}
                or any(type(getattr(result, k)) is not bool
                       for k in ("signed", "encrypted", "restricted", "writable", "attachments", "compared"))):
            raise ValueError("Invalid PDF protection")
        return result


def has_image(resources, depth=0, seen=None):
    if depth > 8 or resources is None:
        return False
    seen = seen if seen is not None else set()
    if len(seen) > 1000:
        return False
    resources = resources.get_object()
    objects = resources.get("/XObject", {})
    objects = objects.get_object() if hasattr(objects, "get_object") else objects
    for reference in objects.values():
        identity = (
            getattr(reference, "idnum", None),
            getattr(reference, "generation", None),
            id(reference) if not hasattr(reference, "idnum") else 0,
        )
        if identity in seen:
            continue
        seen.add(identity)
        obj = reference.get_object()
        if obj.get("/Subtype") == "/Image":
            return True
        if obj.get("/Subtype") == "/Form" and has_image(
            obj.get("/Resources"), depth + 1, seen
        ):
            return True
    return False




def _uncheckable(path, reason, **values):
    return PdfResult(str(path), "uncheckable", reason=reason, **values)


def _has_signature(form):
    """Whether a form contains a signature field, also below other fields."""
    pending = list(form.get_object().get("/Fields", ())) if form else []
    visited = set()
    found = False
    while pending:
        if len(visited) > 10000:
            raise ValueError("Too many form fields")
        reference = pending.pop()
        identity = getattr(reference, "idnum", id(reference))
        if identity in visited:
            continue
        visited.add(identity)
        field = reference.get_object()
        found |= field.get("/FT") == "/Sig" or field.get("/Type") == "/Sig"
        pending.extend(field.get("/Kids", ()))
    return found


class _PageFindings:
    """Page numbers by finding, collected page by page; the text itself is never kept."""

    def __init__(self):
        self.empty, self.sparse, self.images, self.unreadable, self.scant_scan, self.graphics = ([] for _ in range(6))
        self.first_text = self.suspicious = self.highest = 0

    def add(self, number, page, text):
        from .comparison import suspicion
        useful = sum(character.isalnum() for character in text)
        nonspace, unusable = unusable_fraction(text)
        unreadable = nonspace >= MIN_TEXT_CHARACTERS and unusable > UNREADABLE_FRACTION
        if unreadable:
            self.unreadable.append(number)
        elif useful == 0:
            self.empty.append(number)
        elif useful < 15:
            self.sparse.append(number)
        image, coverage, paths = self._graphics(page, useful)
        if useful and not unreadable:
            self.first_text = self.first_text or number
            score = suspicion(text, page.get("/Resources"), coverage, unusable)
            if score > self.highest:
                self.suspicious, self.highest = number, score
        if image:
            self.images.append(number)
            if (useful and not unreadable and coverage >= SCAN_IMAGE_FRACTION
                    and sum(not c.isspace() and not unusable_character(c) for c in text) < SCAN_TEXT_LIMIT):
                self.scant_scan.append(number)
        elif not useful and paths:
            self.graphics.append(number)

    @staticmethod
    def _graphics(page, useful):
        """Image, its share of the page, and paths; a page with much text and no image is not read again."""
        from .page_graphics import may_contain_inline_image, page_graphics
        if useful < SCAN_TEXT_LIMIT or has_image(page.get("/Resources")) or may_contain_inline_image(page):
            return page_graphics(page)
        return False, 0.0, False

    def status(self, count):
        if self.unreadable:
            return "partial" if self.scant_scan or set(self.empty) & set(self.images) else "unreadable"
        return "none" if len(self.empty) == count else "partial" if self.empty else "text"


def _inspect_pages(path, reader, form, **values):
    """Result of a readable document; ``values`` are its document-wide findings."""
    from .special import exceeds_a2, file_specs, filled_widgets
    count = len(reader.pages)
    if not 1 <= count <= MAX_PAGES:
        return _uncheckable(path, "pages")
    root = reader.root_object
    findings = _PageFindings()
    form_pages, large_pages = [], []
    possible_attachments = bool(root.get('/Names') or root.get('/AF'))
    for number, page in enumerate(reader.pages, 1):
        possible_attachments |= bool(page.get('/Annots') or page.get('/AF'))
        if form and next(filled_widgets(page), None) is not None:
            form_pages.append(number)
        if exceeds_a2(page):
            large_pages.append(number)
        text = page.extract_text() or ""
        if len(text) > 1000000:
            return _uncheckable(path, "text_limit")
        findings.add(number, page, text)
    return PdfResult(
        str(path),
        findings.status(count),
        count,
        tuple(findings.empty),
        tuple(findings.sparse),
        tuple(findings.images),
        unreadable=tuple(findings.unreadable),
        scant_scan=tuple(findings.scant_scan), graphics=tuple(findings.graphics),
        attachments=possible_attachments and next(file_specs(reader), None) is not None,
        form_pages=tuple(form_pages), large_pages=tuple(large_pages),
        text_page=findings.first_text, suspicious_page=findings.suspicious, **values,
    )


def _unlock(path, reader, password):
    """Protection of the document as values of its result, or the final result if it stays locked."""
    if not reader.is_encrypted:
        return dict(protection="none", encrypted=False, restricted=False), None
    encryption = reader.trailer["/Encrypt"].get_object()
    if encryption.get("/Filter") != "/Standard":
        return {}, _uncheckable(path, "certificate", protection="certificate", encrypted=True)
    permission = int(encryption.get("/P", 0))
    restricted = not (permission & 8 and permission & 16)
    if not reader.decrypt(password or ""):
        return {}, _uncheckable(path, "password", protection="password", encrypted=True, restricted=restricted)
    return dict(protection="permissions" if restricted else "encrypted", encrypted=True, restricted=restricted), None


def analyze(path, password=None):
    logging.getLogger("pypdf").disabled = True
    from pypdf import PdfReader

    class CertificateEncryption(Exception):
        pass

    class InspectionReader(PdfReader):
        def _handle_encryption(self, password):
            if self.trailer["/Encrypt"].get_object().get("/Filter") == "/Adobe.PubSec":
                raise CertificateEncryption()
            super()._handle_encryption(password)

    try:
        info = Path(path).stat()
        attributes = getattr(info, "st_file_attributes", 0)
        if attributes & (0x1000 | 0x40000 | 0x400000):
            return _uncheckable(path, "placeholder")
        if info.st_size > MAX_BYTES:
            return _uncheckable(path, "too_large")
        with open(path, "rb") as source:
            data = source.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES or not data.startswith(b"%PDF-"):
            return _uncheckable(path, "invalid")
        reader = InspectionReader(io.BytesIO(data), strict=True)
        values, locked = _unlock(path, reader, password)
        if locked:
            return locked
        root = reader.root_object
        form = root.get("/AcroForm")
        if form and '/XFA' in form.get_object():
            return _uncheckable(path, 'xfa', unsupported='xfa')
        if '/Collection' in root:
            return _uncheckable(path, 'collection', unsupported='collection')
        signed = _has_signature(form) or bool(root.get("/Perms"))
        if signed:
            values["protection"] = "signature"
        return _inspect_pages(path, reader, form, signed=signed,
                              writable=bool(info.st_mode & 0o222) and not attributes & 1, **values)
    except CertificateEncryption:
        return _uncheckable(path, "certificate", protection="certificate", encrypted=True)
    except Exception:
        # Parser messages can contain document data; return only a fixed classification.
        return _uncheckable(path, "damaged", protection="unknown")
