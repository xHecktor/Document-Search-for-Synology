"""Display texts for the keys the PDF check stores: reasons, protection, hints, notes.

Results, the cache and the saved scan keep the keys (see ``keys``). The functions here
translate them when a window shows them or the CSV report is written, in the GUI thread.
"""

from PySide6.QtCore import QObject


class PdfAuditLabelTexts(QObject):
    pass


def reason_text(key):
    """Displayed reason; an unknown value is shown unchanged."""
    texts = {
        "placeholder": PdfAuditLabelTexts.tr("Online placeholder; it is not downloaded."),
        "too_large": PdfAuditLabelTexts.tr("PDF larger than 128 MiB; not checked completely."),
        "invalid": PdfAuditLabelTexts.tr("Not a valid PDF file, or the size limit was exceeded."),
        "certificate": PdfAuditLabelTexts.tr("Certificate encryption is not supported."),
        "password": PdfAuditLabelTexts.tr("Open password required, or the password is not correct."),
        "xfa": PdfAuditLabelTexts.tr(
            "Dynamic forms are built only when the file is opened. The PDF check cannot capture their content."),
        "collection": PdfAuditLabelTexts.tr("The documents of this PDF portfolio are embedded files."),
        "pages": PdfAuditLabelTexts.tr("No pages or more than 10,000 pages; not checked completely."),
        "text_limit": PdfAuditLabelTexts.tr("The text on one page exceeds the check limit."),
        "damaged": PdfAuditLabelTexts.tr("PDF damaged, not reachable or not safely analyzable."),
        "timeout": PdfAuditLabelTexts.tr("Time limit of 60 seconds exceeded."),
        "worker_failed": PdfAuditLabelTexts.tr("The PDF check process could not check the file completely."),
        "link": PdfAuditLabelTexts.tr("Links are not followed automatically."),
        "outside": PdfAuditLabelTexts.tr("The file points outside the selected folder."),
        "network": PdfAuditLabelTexts.tr("Network access is not enabled."),
        "changed": PdfAuditLabelTexts.tr("The file was changed during the check."),
        "unreachable": PdfAuditLabelTexts.tr("File not reachable."),
        "memory_limit": PdfAuditLabelTexts.tr("The memory limit of the check process could not be set."),
        "preparation_failed": PdfAuditLabelTexts.tr("Authorized PDF preparation failed."),
        "not_local": PdfAuditLabelTexts.tr("Not completely available locally. Not downloaded."),
        "smb_not_confirmed": PdfAuditLabelTexts.tr("SMB access not confirmed."),
    }
    return texts.get(key, key)


def protection_text(key):
    texts = {
        "none": PdfAuditLabelTexts.tr("No protection"),
        "password": PdfAuditLabelTexts.tr("Open password required"),
        "permissions": PdfAuditLabelTexts.tr("Editing or copying restrictions"),
        "signature": PdfAuditLabelTexts.tr("Digital signature / signature field"),
        "encrypted": PdfAuditLabelTexts.tr("Encrypted (unlocked)"),
        "certificate": PdfAuditLabelTexts.tr("Certificate encryption (not supported)"),
        "unknown": PdfAuditLabelTexts.tr("Not safely analyzable"),
    }
    return texts.get(key, key)


def note_text(key):
    texts = {
        "tesseract_missing": PdfAuditLabelTexts.tr("Suspicious, comparison not possible (Tesseract missing)"),
        "languages_missing": PdfAuditLabelTexts.tr("Suspicious, comparison not possible (OCR language packs missing)"),
        "incomplete": PdfAuditLabelTexts.tr("Suspicious, comparison could not be completed."),
    }
    return texts.get(key, key)


def hint_text(key, *, full=False):
    """Short chip caption or full sentence of a document hint (see ``special.hint_keys``)."""
    if full:
        texts = {
            "attachments": PdfAuditLabelTexts.tr("Contains attachments (e.g. e-invoice)."),
            "forms": PdfAuditLabelTexts.tr("Form values are not in the page text; search does not find entries."),
            "scant_scan": PdfAuditLabelTexts.tr("Pages with a large image and a short visible text layer."),
            "graphics": PdfAuditLabelTexts.tr("No text, probably graphics or text converted to outlines."),
            "large": PdfAuditLabelTexts.tr("At least one visible page is larger than A2."),
            "image_text": PdfAuditLabelTexts.tr(
                "Parts of the page only as an image. The comparison found additional text in the page image."),
        }
    else:
        texts = {
            "attachments": PdfAuditLabelTexts.tr("Attachments"),
            "forms": PdfAuditLabelTexts.tr("Form values"),
            "scant_scan": PdfAuditLabelTexts.tr("Scan with little text"),
            "graphics": PdfAuditLabelTexts.tr("Graphics pages"),
            "large": PdfAuditLabelTexts.tr("Large pages"),
            "image_text": PdfAuditLabelTexts.tr("Parts only as an image"),
            "comparison": PdfAuditLabelTexts.tr("Suspicious"),
        }
    return texts.get(key, key)


def error_text(key):
    """Refusal raised as ``AuditConfigurationError``; any other message is shown unchanged."""
    texts = {
        "smb_disabled": PdfAuditLabelTexts.tr("SMB check is not enabled."),
        "placeholder_folder": PdfAuditLabelTexts.tr("The selected folder is an online placeholder."),
        "network_folder": PdfAuditLabelTexts.tr("The folder points to a network path."),
        "too_many": PdfAuditLabelTexts.tr("More than 200,000 PDFs; choose smaller folders."),
        "preview_placeholder": PdfAuditLabelTexts.tr("Online placeholder or link. No preview loaded."),
        "preview_smb": PdfAuditLabelTexts.tr("SMB preview was not allowed."),
        "trial_placeholder": PdfAuditLabelTexts.tr("Online placeholders and links are not read."),
        "trial_smb": PdfAuditLabelTexts.tr("SMB processing not confirmed."),
        "page_unreadable": PdfAuditLabelTexts.tr("Page not readable."),
        "page_format": PdfAuditLabelTexts.tr("Invalid page format."),
        "task_changed": PdfAuditLabelTexts.tr("The selected Hot Folder task was changed. Select it again under Programs and updates."),
        "page_render": PdfAuditLabelTexts.tr("The page could not be rendered for the trial recognition."),
    }
    return texts.get(key, key)


def csv_report(results):
    """Header and rows of the CSV report in the interface language; the status column keeps its key."""
    from .special import hint_labels

    #: Column headers of the CSV report of the PDF check.
    header = [PdfAuditLabelTexts.tr("File path", "CSV column"), PdfAuditLabelTexts.tr("Result", "CSV column"),
              PdfAuditLabelTexts.tr("Pages", "CSV column"), PdfAuditLabelTexts.tr("Without text", "CSV column"),
              PdfAuditLabelTexts.tr("Little text", "CSV column"), PdfAuditLabelTexts.tr("Image pages", "CSV column"),
              PdfAuditLabelTexts.tr("Probably a scan without OCR", "CSV column"),
              PdfAuditLabelTexts.tr("Note", "CSV column"), PdfAuditLabelTexts.tr("Hints", "CSV column")]
    yes, no = PdfAuditLabelTexts.tr("Yes", "CSV value"), PdfAuditLabelTexts.tr("No", "CSV value")
    rows = tuple(
        (result.path, result.status, result.pages, ','.join(map(str, result.no_text)), ','.join(map(str, result.sparse)),
         ','.join(map(str, result.image_pages)), yes if result.suspected_scan else no, reason_text(result.reason),
         ' · '.join(hint_labels(result, full=True)))
        for result in results)
    return header, rows
