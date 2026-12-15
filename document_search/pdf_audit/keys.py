"""Keys the PDF check stores instead of display texts; no Qt import for the check process."""

from ..errors import ConfigurationError


# Keys of PdfResult.reason for files the check could not inspect.
REASONS = (
    "placeholder", "too_large", "invalid", "certificate", "password", "xfa", "collection", "pages",
    "text_limit", "damaged", "timeout", "worker_failed", "link", "outside", "network", "changed",
    "unreachable", "memory_limit", "preparation_failed", "not_local", "smb_not_confirmed",
)
PROTECTIONS = ("none", "password", "permissions", "signature", "encrypted", "certificate", "unknown")
# Keys of PdfResult.comparison_note when the image comparison could not run.
NOTES = ("tesseract_missing", "languages_missing", "incomplete")

# Results saved before 0.46.2 stored the German display text.
LEGACY_REASONS = {
    "Online-Platzhalter; wird nicht heruntergeladen.": "placeholder",
    "PDF größer als 128 MiB; nicht vollständig geprüft.": "too_large",
    "Keine gültige PDF-Datei oder Größenlimit überschritten.": "invalid",
    "Zertifikatsverschlüsselung wird nicht unterstützt.": "certificate",
    "Öffnungspasswort erforderlich oder Passwort nicht korrekt.": "password",
    "Dynamische Formulare werden erst beim Öffnen aufgebaut. Die PDF-Prüfung kann ihren Inhalt nicht erfassen.": "xfa",
    "Die Dokumente dieser PDF-Mappe liegen als eingebettete Dateien vor.": "collection",
    "Keine Seiten oder mehr als 10.000 Seiten; nicht vollständig geprüft.": "pages",
    "Textmenge einer Seite überschreitet das Prüf-Limit.": "text_limit",
    "PDF beschädigt, nicht erreichbar oder nicht sicher analysierbar.": "damaged",
    "Zeitlimit von 60 Sekunden überschritten.": "timeout",
    "PDF-Prüfprozess konnte die Datei nicht vollständig prüfen.": "worker_failed",
    "Verknüpfung wird nicht automatisch verfolgt.": "link",
    "Datei verweist außerhalb des ausgewählten Ordners.": "outside",
    "Netzwerkzugriff nicht aktiviert.": "network",
    "Datei wurde während der Prüfung verändert.": "changed",
    "Datei nicht erreichbar.": "unreachable",
    "Der Speichergrenzwert des Prüfprozesses konnte nicht gesetzt werden.": "memory_limit",
    "Autorisierte PDF-Vorbereitung fehlgeschlagen.": "preparation_failed",
    "Nicht vollständig lokal verfügbar. Keine Bereitstellung.": "not_local",
    "SMB-Zugriff nicht bestätigt.": "smb_not_confirmed",
}
LEGACY_NOTES = {
    "Auffällig, Abgleich nicht möglich (Tesseract fehlt)": "tesseract_missing",
    "Auffällig, Abgleich nicht möglich (OCR-Sprachpakete fehlen)": "languages_missing",
    "Auffällig, Abgleich konnte nicht abgeschlossen werden.": "incomplete",
}


def stored_reason(value):
    """The key for a reason read from the cache; older entries hold German text."""
    return LEGACY_REASONS.get(value, value)


def stored_note(value):
    return LEGACY_NOTES.get(value, value)


class AuditConfigurationError(ConfigurationError):
    """A folder the check refuses; ``key`` selects the displayed text (see ``error_text``)."""

    def __init__(self, key):
        super().__init__(key)
        self.key = key
