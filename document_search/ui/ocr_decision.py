"""Shared OCR decisions. Credentials are collected for the current run only."""
from time import perf_counter

from PySide6.QtCore import QObject

from .kit import DecisionDialog
from .latency import OpenMeasurement
from .pdf_audit_model import protection_label


class OcrDecisionTexts(QObject):
    pass


# Skip reasons are stored in the OCR queue; the OCR engine shows their text.
PROTECTED = 'protected'
CERTIFICATE = 'certificate'


def overlay_option():
    return (
        'overlay', OcrDecisionTexts.tr("Overlay a text layer"),
        (OcrDecisionTexts.tr("Pages stay as they are: same sharpness, same file size."),
         OcrDecisionTexts.tr("Search finds the words.")),
        (OcrDecisionTexts.tr("The unreadable text is kept invisibly. Copying or reading aloud in other programs returns the recognized text together with control characters."),), True,
    )


def repair_option():
    return (
        'repair', OcrDecisionTexts.tr("Repair the character mapping"),
        (OcrDecisionTexts.tr("Text stays copyable; images and original fonts are kept."),),
        (OcrDecisionTexts.tr("Pages with an uncertain mapping get an additional text layer."),), False,
    )


def force_option():
    return (
        'force', OcrDecisionTexts.tr("Rebuild pages as images"),
        (OcrDecisionTexts.tr("Unreadable text is removed; copying returns only the recognized text."),
         OcrDecisionTexts.tr("Search finds the words.")),
        (OcrDecisionTexts.tr("Pages become images: the file grows considerably (sample manual with 16 pages: 8.9 instead of 0.3 MB), text looks softer when zoomed in, links and form fields are lost."),),
    )


def protected_file(result):
    return result.encrypted or result.restricted or result.signed


def unreadable_text(files, pages):
    if files == 1:
        subject = OcrDecisionTexts.tr("1 PDF (%Ln page(s)) looks correct, but its text cannot be read.", "", pages)
    else:
        subject = (OcrDecisionTexts.tr("%1 PDFs (%2 pages) look correct, but their text cannot be read.")
                   .replace('%1', str(files)).replace('%2', str(pages)))
    return subject + ' ' + OcrDecisionTexts.tr(
        "The embedded fonts have no mapping to letters: extracting them yields only control characters. Search (Universal Search and this app) finds nothing in them, and copying returns garbled characters. The visible letters are themselves the broken text, so it cannot simply be replaced.")


def mismatch_text(files, pages):
    if files == 1:
        subject = OcrDecisionTexts.tr("1 PDF (%Ln page(s)) looks correct, but its text does not match the page image (wrongly mapped font or faulty earlier text recognition).", "", pages)
    else:
        subject = (OcrDecisionTexts.tr("%1 PDFs (%2 pages) look correct, but their text does not match the page image (wrongly mapped font or faulty earlier text recognition).")
                   .replace('%1', str(files)).replace('%2', str(pages)))
    return subject + ' ' + OcrDecisionTexts.tr("Search does not find the visible words.")


def add_text_actions(dialog, engine, textonly_pdf, repair_recommended, mismatch_files):
    """Choice of what happens to pages with unusable text."""
    section = dialog.section('')
    force = force_option()
    if engine == 'tesseract' and textonly_pdf:
        section.choice('unreadable_action', [
            (*overlay_option()[:4], not repair_recommended),
            (*repair_option()[:4], repair_recommended),
            force,
        ])
    else:
        section.note(force[1])
        section.note('\n'.join([*(f'+ {line}' for line in force[2]), *(f'− {line}' for line in force[3])]))
        section.note(OcrDecisionTexts.tr("“Overlay a text layer” needs Tesseract with a text-only layer, which is not ready here. The selected OCR engine recognizes the pages."), tone='warning')
    affected = (OcrDecisionTexts.tr("Only pages with unreadable or differing text are affected.") if mismatch_files
                else OcrDecisionTexts.tr("Only pages with unreadable text are affected."))
    section.note(affected + ' ' + OcrDecisionTexts.tr(
        "Readable pages stay unchanged. With “Replace original”, a backup is created as always."))


def add_forms(dialog, files, replacing):
    section = dialog.section(OcrDecisionTexts.tr("Form values (%Ln PDF(s))", "", files),
                             OcrDecisionTexts.tr("Form values are not in the page text; search does not find entries."))
    if replacing:
        section.note(OcrDecisionTexts.tr("Choose an OCR copy to merge form values into the page."))
    else:
        section.check('flatten_forms', OcrDecisionTexts.tr("Merge form values into the page"))


def add_protected(dialog, protected):
    """Explicit permissions per kind of protection."""
    section = dialog.section(OcrDecisionTexts.tr("Protected (%Ln PDF(s))", "", len(protected)))
    section.details(OcrDecisionTexts.tr("Affected files"), [
        f'{result.path} · {protection_label(result)}' for result in protected
    ])
    supported = [result for result in protected if result.protection != 'certificate']
    if any(result.protection == 'certificate' for result in protected):
        section.note(OcrDecisionTexts.tr("Certificate encryption is skipped. A PDF printer can recreate the pages."),
                     tone='warning')
    if any(result.restricted for result in supported):
        section.check('allow_restricted', OcrDecisionTexts.tr(
            "I am authorized to lift the editing/copying restrictions of these files for OCR."))
    if any(result.signed for result in supported):
        section.check('allow_signed', OcrDecisionTexts.tr(
            "Process these files despite a signature or signature field; signatures lose their validity. When replacing, an unchanged backup is kept."))
    if any(result.encrypted for result in supported):
        section.check('allow_unprotected_output', OcrDecisionTexts.tr(
            "Explicitly allow unencrypted OCR output for these files. The source protection is not restored."))
    if any(result.protection == 'password' for result in supported):
        section.password('password', OcrDecisionTexts.tr("Open password (for this job only)"))


def ocr_decision(parent, *, protected=(), unreadable=(0, 0), engine='tesseract',
                 textonly_pdf=True, confirmation='', accept=None,
                 form_files=0, attachment_files=0, replacing=False, mismatch=(0, 0),
                 repair_recommended=False):
    started = perf_counter()
    files, mismatch_files = unreadable[0], mismatch[0]
    title = (OcrDecisionTexts.tr("Text not readable") if files
             else OcrDecisionTexts.tr("Text differs from the page image") if mismatch_files
             else OcrDecisionTexts.tr("Confirm OCR job"))
    paragraphs = []
    if files:
        paragraphs.append(unreadable_text(*unreadable))
    if mismatch_files:
        paragraphs.append(mismatch_text(*mismatch))
    intro = '\n\n'.join(paragraphs) or confirmation
    dialog = DecisionDialog(title, intro, parent, accept=accept or OcrDecisionTexts.tr("Start OCR"))
    OpenMeasurement(dialog, 'pdf_permission', started)
    if files or mismatch_files:
        add_text_actions(dialog, engine, textonly_pdf, repair_recommended, mismatch_files)
        if confirmation:
            dialog.section(OcrDecisionTexts.tr("Job and destination"), confirmation)
    if form_files:
        add_forms(dialog, form_files, replacing)
    if attachment_files and replacing:
        section = dialog.section(OcrDecisionTexts.tr("Attachments (%Ln PDF(s))", "", attachment_files),
                                 OcrDecisionTexts.tr("The app checks the names and contents of all attachments before saving."))
        section.check('allow_attachment_replace', OcrDecisionTexts.tr("Replace originals with embedded attachments"))
    if protected:
        add_protected(dialog, protected)
    return dialog


def permissions_for(result, values):
    if result.protection == 'certificate':
        return {'skip_reason': CERTIFICATE}
    checks = {
        'allow_signed': result.signed,
        'allow_restricted': result.restricted,
        'allow_unprotected_output': result.encrypted,
    }
    if any(needed and not values.get(key, False) for key, needed in checks.items()):
        return {'skip_reason': PROTECTED}
    options = {key: bool(values.get(key, False)) for key in checks}
    if result.protection == 'password':
        options.update(password=values.get('password', ''), ask_password=True)
    return options


def retry_password(parent, path):
    dialog = DecisionDialog(OcrDecisionTexts.tr("Open password"),
                            OcrDecisionTexts.tr("%1\nThe open password does not match this file.").replace('%1', str(path)),
                            parent, accept=OcrDecisionTexts.tr("Try password"), reject=OcrDecisionTexts.tr("Skip file"))
    dialog.section('').password('password', OcrDecisionTexts.tr("Open password (for this job only)"))
    accepted = dialog.exec() == dialog.DialogCode.Accepted
    values = dialog.values()
    dialog.deleteLater()
    return values['password'] if accepted else None
