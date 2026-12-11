"""Read-only all-page inspection; persist counts/page numbers, never extracted text."""

from dataclasses import asdict, dataclass
import io
import logging
from pathlib import Path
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
        if (result.protection not in PROTECTION_LABELS or result.unsupported not in {'', 'xfa', 'collection'}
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


PROTECTION_LABELS = {
    "none": "Ohne Schutz", "password": "Öffnungspasswort erforderlich",
    "permissions": "Bearbeitungs-/Kopierbeschränkungen", "signature": "Digitale Signatur / Signaturfeld",
    "encrypted": "Verschlüsselt (entsperrt)", "certificate": "Zertifikatsverschlüsselung (nicht unterstützt)",
    "unknown": "Nicht sicher analysierbar",
}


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
        if getattr(info, "st_file_attributes", 0) & (0x1000 | 0x40000 | 0x400000):
            return PdfResult(
                str(path),
                "uncheckable",
                reason="Online-Platzhalter; wird nicht heruntergeladen.",
            )
        if info.st_size > MAX_BYTES:
            return PdfResult(
                str(path),
                "uncheckable",
                reason="PDF größer als 128 MiB; nicht vollständig geprüft.",
            )
        with open(path, "rb") as source:
            data = source.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES or not data.startswith(b"%PDF-"):
            return PdfResult(
                str(path),
                "uncheckable",
                reason="Keine gültige PDF-Datei oder Größenlimit überschritten.",
            )
        reader = InspectionReader(io.BytesIO(data), strict=True)
        encrypted, restricted = reader.is_encrypted, False
        protection = "none"
        if encrypted:
            encryption = reader.trailer["/Encrypt"].get_object()
            if encryption.get("/Filter") != "/Standard":
                return PdfResult(str(path), "uncheckable", protection="certificate", encrypted=True,
                                 reason="Zertifikatsverschlüsselung wird nicht unterstützt.")
            permission = int(encryption.get("/P", 0))
            restricted = not (permission & 8 and permission & 16)
            if not reader.decrypt(password or ""):
                return PdfResult(str(path), "uncheckable", protection="password", encrypted=True,
                                 restricted=restricted,
                                 reason="Öffnungspasswort erforderlich oder Passwort nicht korrekt.")
            protection = "permissions" if restricted else "encrypted"
        root = reader.root_object
        signed = bool(root.get("/Perms"))
        form = root.get("/AcroForm")
        if form and '/XFA' in form.get_object():
            return PdfResult(str(path), 'uncheckable', unsupported='xfa',
                             reason='Dynamische Formulare werden erst beim Öffnen aufgebaut. Die PDF-Prüfung kann ihren Inhalt nicht erfassen.')
        if '/Collection' in root:
            return PdfResult(str(path), 'uncheckable', unsupported='collection',
                             reason='Die Dokumente dieser PDF-Mappe liegen als eingebettete Dateien vor.')
        pending = list(form.get_object().get("/Fields", ())) if form else []
        visited = set()
        while pending:
            if len(visited) > 10000:
                raise ValueError("Too many form fields")
            reference = pending.pop()
            identity = getattr(reference, "idnum", id(reference))
            if identity in visited:
                continue
            visited.add(identity)
            field = reference.get_object()
            if field.get("/FT") == "/Sig" or field.get("/Type") == "/Sig":
                signed = True
            pending.extend(field.get("/Kids", ()))
        count = len(reader.pages)
        if not 1 <= count <= MAX_PAGES:
            return PdfResult(
                str(path),
                "uncheckable",
                reason="Keine Seiten oder mehr als 10.000 Seiten; nicht vollständig geprüft.",
            )
        from .page_graphics import may_contain_inline_image, page_graphics
        from .comparison import suspicion
        from .special import exceeds_a2, file_specs, filled_widgets
        empty, sparse, images, unreadable, scant_scan, graphics = [], [], [], [], [], []
        form_pages, large_pages = [], []
        possible_attachments = bool(root.get('/Names') or root.get('/AF'))
        first_text = candidate = highest = 0
        for number, page in enumerate(reader.pages, 1):
            possible_attachments |= bool(page.get('/Annots') or page.get('/AF'))
            if form and next(filled_widgets(page), None) is not None:
                form_pages.append(number)
            if exceeds_a2(page):
                large_pages.append(number)
            text = page.extract_text() or ""
            if len(text) > 1000000:
                return PdfResult(
                    str(path),
                    "uncheckable",
                    reason="Textmenge einer Seite überschreitet das Prüf-Limit.",
                )
            useful = sum(character.isalnum() for character in text)
            nonspace, unusable = unusable_fraction(text)
            unreadable_page = nonspace >= MIN_TEXT_CHARACTERS and unusable > UNREADABLE_FRACTION
            if unreadable_page:
                unreadable.append(number)
            elif useful == 0:
                empty.append(number)
            elif useful < 15:
                sparse.append(number)
            resources = page.get('/Resources')
            image_resource = has_image(resources) if useful >= SCAN_TEXT_LIMIT else False
            if useful < SCAN_TEXT_LIMIT or image_resource or may_contain_inline_image(page):
                image, coverage, paths = page_graphics(page)
            else:
                image, coverage, paths = False, 0.0, False
            if useful and not unreadable_page:
                if not first_text:
                    first_text = number
                score = suspicion(text, resources, coverage, unusable)
                if score > highest:
                    candidate, highest = number, score
            if image:
                images.append(number)
                if (useful and number not in unreadable and coverage >= SCAN_IMAGE_FRACTION
                        and sum(not c.isspace() and not unusable_character(c) for c in text) < SCAN_TEXT_LIMIT):
                    scant_scan.append(number)
            elif not useful and paths:
                graphics.append(number)
        if unreadable:
            status = "partial" if scant_scan or set(empty) & set(images) else "unreadable"
        else:
            status = "none" if len(empty) == count else "partial" if empty else "text"
        return PdfResult(
            str(path),
            status,
            count,
            tuple(empty),
            tuple(sparse),
            tuple(images),
            signed=signed,
            protection="signature" if signed else protection,
            encrypted=encrypted, restricted=restricted,
            writable=bool(info.st_mode & 0o222) and not bool(getattr(info, "st_file_attributes", 0) & 1),
            unreadable=tuple(unreadable),
            scant_scan=tuple(scant_scan), graphics=tuple(graphics),
            attachments=possible_attachments and next(file_specs(reader), None) is not None,
            form_pages=tuple(form_pages), large_pages=tuple(large_pages),
            text_page=first_text, suspicious_page=candidate,
        )
    except CertificateEncryption:
        return PdfResult(str(path), "uncheckable", protection="certificate", encrypted=True,
                         reason="Zertifikatsverschlüsselung wird nicht unterstützt.")
    except Exception:
        # Parser messages can contain document data; return only a fixed classification.
        return PdfResult(
            str(path),
            "uncheckable",
            reason="PDF beschädigt, nicht erreichbar oder nicht sicher analysierbar.",
            protection="unknown",
        )
