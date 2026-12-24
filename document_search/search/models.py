from dataclasses import dataclass
import posixpath
import unicodedata

from ..errors import ProtocolError
from .highlights import START
from PySide6.QtCore import QObject


class ModelsTexts(QObject):
    pass


META_FIELDS = {
    "SYNOMDFSCreationDate": "Erstellt",
    "SYNOMDContentCreationDate": "Aufgenommen",
    "SYNOMDLastUsedDate": "Zuletzt verwendet",
    "SYNOMDAuthors": "Autor",
    "SYNOMDOwnerUserName": "Besitzer",
    "SYNOMDCreator": "Programm",
    "SYNOMDTitle": "Titel",
    "SYNOMDAlbum": "Album",
    "SYNOMDRecordingYear": "Jahr",
    "SYNOMDMusicalGenre": "Genre",
    "SYNOMDDurationSecond": "Dauer (Sekunden)",
    "SYNOMDAcquisitionMake": "Kamera",
    "SYNOMDAcquisitionModel": "Kameramodell",
    "SYNOMDISOSpeed": "ISO",
    "SYNOMDExposureTimeString": "Belichtungszeit",
    "SYNOMDAperture": "Blende",
    "SYNOMDResolutionWidthDPI": "Breite",
    "SYNOMDResolutionHeightDPI": "Höhe",
    "SYNOMDOwnerUserID": "Besitzer-ID",
    "SYNOMDOwnerGroupID": "Gruppen-ID",
    "SYNOMDComposer": "Komponist",
    "SYNOMDAudioSampleRate": "Audio-Abtastrate",
    "SYNOMDDescription": "Beschreibung",
    "SYNOMDStarRating": "Bewertung",
    "SYNOMDAudioBitRate": "Audiobitrate",
    "SYNOMDVideoBitRate": "Videobitrate",
    "SYNOMDCodecs": "Codec",
}


@dataclass(frozen=True)
class SearchHit:
    name: str
    share_path: str
    nas_path: str
    is_dir: bool
    extension: str = ""
    size: int | None = None
    modified: str = ""
    relevance: float | None = None
    readable: bool = True
    doc_id: str = ""
    metadata: tuple[tuple[str, str], ...] = ()
    snippets: tuple[str, ...] = ()
    highlight_keyword: str = ""
    match_source: str = "unknown"

    variant_index: int = 0
    variant_text: str = ""
    source: str = "universal"
    labels: tuple[str, ...] = ()
    variant_matches: tuple[int,...] = ()
    # Abnahme S-d, Punkt 5: gefunden über diese Schreibweise im Dateinamen (sonst leer).
    # Abnahme S-e: bei ``spelling_source == "inhalt"`` die Art („getrennt“, „ue statt ü“ …).
    spelling: str = ""
    spelling_source: str = ""
    # Abnahme S-e, Punkt 11: Vorschau „Gefunden als „…“ (Art).“
    spelling_found: str = ""
    spelling_detail: str = ""

    account_username: str = ""
    account_id: str = ""
    merged_identity: str = ""
    visible_accounts: tuple[tuple[str, str, str], ...] = ()
    universal_accounts: tuple[str, ...] = ()
    drive_owner: str = ""
    drive_path: str = ""
    photo_tags: tuple[str, ...] = ()
    photo_places: tuple[str, ...] = ()
    photo_people: tuple[str, ...] = ()
    photo_taken: str = ""
    from_photos: bool = False
    photo_coordinates: tuple[float, float] | None = None
    photo_place_inferred: bool = False
    photo_revision: str = ""
    photo_concepts: tuple[str, ...] = ()
    photo_albums: tuple[str, ...] = ()
    photo_camera: tuple[str, ...] = ()
    photo_lens: tuple[str, ...] = ()
    photo_focal_length: tuple[str, ...] = ()
    photo_exposure: tuple[str, ...] = ()
    photo_aperture: tuple[str, ...] = ()
    photo_iso: tuple[str, ...] = ()
    owner_username: str = ""

    @property
    def result_owner(self):
        if self.owner_username:
            return self.owner_username
        if self.source == 'drive':
            return self.drive_owner
        return next((value for label, value in self.metadata if label == 'Besitzer'), '')

    @property
    def result_key(self):
        return ('accounts', self.merged_identity) if self.merged_identity else (self.source, self.share_path)

    @property
    def absolute_nas_path(self):
        path = self.nas_path if self.nas_path.startswith("/") else ""
        if not path:
            path = "/" + self.share_path.lstrip("/")
        if path == "/home" or path.startswith("/home/"):
            if self.account_username:
                path = "/homes/" + self.account_username + path[5:]
        return unicodedata.normalize("NFC", posixpath.normpath("/" + path.lstrip("/")))

    @property
    def file_identity(self):
        return self.doc_id if self.source == "drive" else self.absolute_nas_path

    @classmethod
    def from_payload(cls, value: dict, *, encoding_diagnostics=None, encoding_query=None, account_username="") -> "SearchHit":
        if not isinstance(value, dict):
            raise ProtocolError(lambda: ModelsTexts.tr("A DSM search result is invalid."))
        name = value.get("SYNOMDFSName")
        share = value.get("SYNOMDSharePath")
        path = value.get("SYNOMDPath", "")
        is_dir = value.get("SYNOMDIsDir", "n")
        if (
            not all(isinstance(v, str) for v in (name, share, path))
            or not name
            or not share
        ):
            raise ProtocolError(
                lambda: ModelsTexts.tr("A search result has no valid name or share path.")
            )
        if str(is_dir).lower() not in {"y", "n", "true", "false", "1", "0"}:
            raise ProtocolError(lambda: ModelsTexts.tr("The directory type of a search result is invalid."))
        size = value.get("SYNOMDFSSize")
        if isinstance(size, str) and size.isascii() and size.isdigit():
            size = int(size)
        size = size if type(size) is int and size >= 0 else None
        readable = value.get("readable", True)
        if readable not in (True, False, "true", "false", "y", "n", 1, 0):
            readable = False
        extension = value.get("SYNOMDExtension", "")
        extension = extension if isinstance(extension, str) else ""
        modified = value.get("SYNOMDContentModificationDate", "")
        modified = str(modified) if isinstance(modified, (str, int, float)) else ""
        relevance = value.get("relevance")
        relevance = relevance if type(relevance) in (int, float) else None
        additional = value.get("additional", {})
        doc_id = additional.get("doc_id", "") if isinstance(additional, dict) else ""
        doc_id = (
            str(doc_id)
            if type(doc_id) in (str, int) and len(str(doc_id)) <= 512
            else ""
        )
        highlight_keyword = (
            additional.get("keyword", "") if isinstance(additional, dict) else ""
        )
        highlight_keyword = (
            highlight_keyword[:8192] if isinstance(highlight_keyword, str) else ""
        )
        metadata = tuple(
            (label, str(value[key])[:2048])
            for key, label in META_FIELDS.items()
            if type(value.get(key)) in (str, int, float) and str(value[key])
        )
        highlights = value.get("highlight", {})
        snippets = (
            highlights.get("SYNOMDTextContent", [])
            if isinstance(highlights, dict)
            else []
        )
        if isinstance(snippets, str):
            snippets = [snippets]
        snippets = (
            tuple(text[:4000] for text in snippets[:10] if isinstance(text, str))
            if isinstance(snippets, list)
            else ()
        )
        from .encoding import ZipEncodingDiagnostics
        tracker=encoding_diagnostics if encoding_diagnostics is not None else ZipEncodingDiagnostics()
        tracker.report(name,extension,snippets,identity=(share,doc_id),search=encoding_query)
        if extension.casefold().lstrip('.')=='zip' or name.casefold().endswith('.zip'):
            from .encoding import repair_zip_snippet
            snippets=tuple(repair_zip_snippet(text) for text in snippets)
        return cls(
            name,
            share,
            path,
            str(is_dir).lower() in {"y", "true", "1"},
            extension,
            size,
            modified,
            relevance,
            readable in (True, "true", "y", 1),
            str(doc_id),
            metadata,
            snippets,
            highlight_keyword,
            account_username=account_username,
        )

    def to_payload(self) -> dict:
        return {
            "SYNOMDPath": self.nas_path,
            "SYNOMDSharePath": self.share_path,
            "SYNOMDFSName": self.name,
            "SYNOMDIsDir": "y" if self.is_dir else "n",
        }


@dataclass(frozen=True)
class SearchPage:
    hits: tuple[SearchHit, ...]
    total: int
    offset: int
    size: int
    server_has_error: bool = False
    unavailable_count: int = 0

    @property
    def next_offset(self) -> int | None:
        next_offset = self.offset + len(self.hits)
        return next_offset if self.hits else None
