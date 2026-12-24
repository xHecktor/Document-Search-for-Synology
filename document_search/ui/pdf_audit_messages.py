"""Messages of the PDF check workers: a key and its values, translated in the GUI thread.

Worker threads emit ``AuditMessage`` objects. ``message_text`` turns them into the
displayed text when a window shows them. Plain strings (from the OCR package or a
``ConfigurationError``) pass through unchanged.
"""
from dataclasses import dataclass
from datetime import datetime

from PySide6.QtCore import QObject

from ..formatting import datetime_text, number


class AuditMessageTexts(QObject):
    pass


@dataclass(frozen=True)
class AuditMessage:
    key: str
    # Values for %1, %2, …; a value can be another AuditMessage.
    values: tuple = ()
    # Count for %n in plural messages.
    count: int = 0


def worker_error(error):
    """Message for a ConfigurationError: refusals of the PDF check carry a key."""
    key = getattr(error, 'key', None)
    return AuditMessage('check_refused', (key,)) if key else str(error)


def _text(message):
    key, count = message.key, message.count
    if key == 'check_refused':
        from ..pdf_audit.labels import error_text
        return error_text(message.values[0])
    if key == 'ocr_file':
        from ..ocr.progress import file_progress
        position, total, detail = message.values
        return file_progress(position, total, message_text(detail))
    texts = {
        'compare_progress': lambda: AuditMessageTexts.tr("Comparing text layer with page image · %1 of %Ln PDF(s)", "", message.values[1]),
        'load_empty': lambda: AuditMessageTexts.tr("No saved check available. Choose folders and check PDFs."),
        #: %1 date and time, %2 state of the saved check, %3 loaded results of all results.
        'loaded': lambda: AuditMessageTexts.tr(
            "Saved state of %1 (%2): %3 of %Ln result(s) loaded. Files were not read again. Update the check for current results.", "", message.values[3]),
        #: %1 date and time, %2 state of the saved check, %3 loaded results of all results.
        'loaded_outdated': lambda: AuditMessageTexts.tr(
            "Saved state of %1 (%2): %3 of %Ln result(s) loaded. Files were not read again. Update the check for current results. Older check method. “Check PDFs” updates the results.", "", message.values[3]),
        'state_complete': lambda: AuditMessageTexts.tr("complete"),
        'state_incomplete': lambda: AuditMessageTexts.tr("incomplete / paused"),
        'exported': lambda: AuditMessageTexts.tr("Check results exported."),
        #: %2 taken over unchanged from the cache, %3 checked again.
        'scanned': lambda: AuditMessageTexts.tr("%Ln PDF(s) · %2 taken over unchanged · %3 checked again", "", message.values[0]),
        'cleared': lambda: AuditMessageTexts.tr("PDF check cache deleted."),
        'paused': lambda: AuditMessageTexts.tr("Paused. Checking again reuses unchanged single checks."),
        'paused_saved': lambda: AuditMessageTexts.tr(
            "Paused. Checking again reuses unchanged single checks. %1 of %Ln result(s) saved as the last state.", "", message.values[1]),
        'paused_unsaved': lambda: AuditMessageTexts.tr(
            "Paused. Checking again reuses unchanged single checks. The last state could not be saved; CSV export is possible."),
        'check_failed': lambda: AuditMessageTexts.tr(
            "The PDF check could not be completed. Check the folders and the diagnostic log."),
        'selection_done': lambda: AuditMessageTexts.tr("%Ln selected PDF(s) checked. OCR has not started yet.", "", count),
        'selection_cancelled': lambda: AuditMessageTexts.tr("Check of the selection cancelled."),
        'selection_failed': lambda: AuditMessageTexts.tr("The selected PDFs could not be checked completely."),
        #: %1 processed files, %2 skipped files.
        'ocr_done': lambda: AuditMessageTexts.tr("%1 processed, %2 skipped, %Ln error(s)", "", message.values[2]),
        #: %1 processed files, %2 skipped files.
        'ocr_done_cancelling': lambda: AuditMessageTexts.tr("%1 processed, %2 skipped, %Ln error(s) · cancellation requested", "", message.values[2]),
        #: %1 state of the OCR programs, %2 list of languages.
        'ocr_languages': lambda: AuditMessageTexts.tr("%1 · Available OCR languages: %2"),
        'ocr_cancelled': lambda: AuditMessageTexts.tr("OCR cancelled. Completed files and backups are kept."),
        'ocr_failed': lambda: AuditMessageTexts.tr("OCR failed. Check the installation and the diagnostic log."),
        'paddle_failed_checking': lambda: AuditMessageTexts.tr("PaddleOCR failed: %1 Checking Tesseract …"),
        'paddle_fallback': lambda: AuditMessageTexts.tr("Configured fallback to Tesseract."),
        'trial_done': lambda: AuditMessageTexts.tr("Trial recognition complete. Original unchanged; temporary copies removed."),
        'trial_cancelled': lambda: AuditMessageTexts.tr("Trial recognition cancelled. Original unchanged."),
        'trial_failed': lambda: AuditMessageTexts.tr(
            "Trial recognition not possible. Check the program, language models and file access."),
        'exchange_cancelled': lambda: AuditMessageTexts.tr("External job cancelled. Originals and completed outputs are kept."),
        'exchange_failed': lambda: AuditMessageTexts.tr("External job not completed. Check file access and the diagnostic log."),
        'restored': lambda: AuditMessageTexts.tr("Original restored. The previous version is backed up: %1"),
        'restore_cancelled': lambda: AuditMessageTexts.tr("Restore cancelled before the exchange."),
        'restore_failed': lambda: AuditMessageTexts.tr(
            "Restore not confirmed. Check the proof, unchanged files and access rights; backups are kept."),
    }
    return texts[key]()


def message_text(message):
    """Displayed text of a worker message; call it in the GUI thread."""
    if isinstance(message, datetime):
        return datetime_text(message)
    if type(message) is int:
        return number(message)
    if not isinstance(message, AuditMessage):
        return '' if message is None else str(message)
    text = _text(message)
    if message.key in {'check_refused', 'ocr_file'}:
        return text
    for index in range(len(message.values), 0, -1):
        text = text.replace(f'%{index}', message_text(message.values[index - 1]))
    return text
