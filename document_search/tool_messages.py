"""Keys for messages of program checks, installations and removals.

Providers run in worker threads. They store a message key with its values in
`ToolInfo.message`, report progress with `progress(note(...))` and raise
`ToolError`. Windows translate with `message_text` in the GUI thread. The check
file keeps the keys; messages saved by earlier releases are shown as stored.
"""
from decimal import InvalidOperation

from PySide6.QtCore import QObject

from .errors import ConfigurationError
from .formatting import number


class ToolMessageTexts(QObject):
    pass


SEPARATOR = '\x1f'
# A value that is a message with values of its own keeps them behind this separator.
NESTED = '\x1e'

MESSAGES = {
    # Versions and package sources
    'version_unreadable': lambda: ToolMessageTexts.tr("The program version could not be read unambiguously."),
    'package_unknown': lambda: ToolMessageTexts.tr("Unknown package."),
    'winget_unreachable': lambda: ToolMessageTexts.tr("The WinGet package source cannot be reached."),
    'winget_no_version': lambda: ToolMessageTexts.tr("WinGet did not return an unambiguously readable version."),
    #: %1 is a WinGet package id.
    'winget_query_failed': lambda: ToolMessageTexts.tr("The version query for %1 via WinGet failed. Check the WinGet package source, the internet connection and App Installer."),
    'windows_setup_only': lambda: ToolMessageTexts.tr("Automatic setup is offered on Windows."),
    'ocr_setup_component': lambda: ToolMessageTexts.tr("The component is checked in the OCR setup."),
    'ocr_setup_shows': lambda: ToolMessageTexts.tr("The OCR setup shows existing programs and installation notes."),
    # LibreOffice
    'office_registered': lambda: ToolMessageTexts.tr("LibreOffice is registered. Choose the program path actually in use before another copy is installed."),
    'office_no_winget': lambda: ToolMessageTexts.tr("WinGet is missing. Use the official LibreOffice setup."),
    'office_version_unreadable': lambda: ToolMessageTexts.tr("The version of the chosen LibreOffice program cannot be read."),
    'office_unmanaged': lambda: ToolMessageTexts.tr("No reliable WinGet mapping to the program in use. Use the official setup."),
    'office_unlisted': lambda: ToolMessageTexts.tr("WinGet does not confirm the installation in use unambiguously."),
    'office_uncheckable': lambda: ToolMessageTexts.tr("The program, program path or version source could not be checked reliably."),
    'winget_unavailable': lambda: ToolMessageTexts.tr("WinGet is not available."),
    'office_no_update': lambda: ToolMessageTexts.tr("No confirmed LibreOffice update available."),
    'office_checking_processes': lambda: ToolMessageTexts.tr("Checking running Office processes"),
    'office_open': lambda: ToolMessageTexts.tr("LibreOffice is still open or the process check is not possible. Close documents first."),
    'installation_changed': lambda: ToolMessageTexts.tr("The installation in use has changed or is no longer confirmed. Check again."),
    'installation_state_changed': lambda: ToolMessageTexts.tr("The installation state has changed. Check again before another copy is set up."),
    'winget_installing': lambda: ToolMessageTexts.tr("Installing or updating via WinGet"),
    'checking_result': lambda: ToolMessageTexts.tr("Checking the result"),
    'office_setup_cancelled': lambda: ToolMessageTexts.tr("The Windows permission prompt or the setup was canceled. LibreOffice was not updated; you can try again."),
    #: %1 is the exit code of WinGet.
    'winget_unfinished': lambda: ToolMessageTexts.tr("WinGet did not complete the setup (exit code %1). Check the Windows setup, permissions and internet access."),
    'windows_restart': lambda: ToolMessageTexts.tr("Windows restart required."),
    'check_setup_version': lambda: ToolMessageTexts.tr("Check the setup and the version actually in use."),
    'setup_not_stopped': lambda: ToolMessageTexts.tr("Further steps canceled. The Windows setup already started was not forced to quit."),
    'office_checking_preview': lambda: ToolMessageTexts.tr("Checking the synthetic Office preview"),
    'office_preview_open': lambda: ToolMessageTexts.tr("The new version was recognized; the Office function check is still pending."),
    'office_checked': lambda: ToolMessageTexts.tr("Version and synthetic Office preview checked."),
    'office_preview_failed': lambda: ToolMessageTexts.tr("The synthetic Office preview failed."),
    # Ghostscript
    'ghostscript_purpose': lambda: ToolMessageTexts.tr("Only needed for output as PDF/A."),
    'ghostscript_setup': lambda: ToolMessageTexts.tr("Official Artifex release, checked publisher signature"),
    'ghostscript_missing': lambda: ToolMessageTexts.tr("Ghostscript is missing. Install downloads the official Artifex release and checks the signature."),
    'ghostscript_version_unreadable': lambda: ToolMessageTexts.tr("The Ghostscript version cannot be read."),
    'release_unreachable': lambda: ToolMessageTexts.tr("The official release source cannot be reached at the moment."),
    'ghostscript_license': lambda: ToolMessageTexts.tr("Standalone program; AGPL license by Artifex."),
    'ghostscript_broken': lambda: ToolMessageTexts.tr("Ghostscript cannot be run successfully at the chosen path."),
    #: %1 is the stage (release, download, signature, setup, function check), %2 the reason.
    'ghostscript_stage_failed': lambda: ToolMessageTexts.tr("Ghostscript – %1: %2 Open the log."),
    'stage_release': lambda: ToolMessageTexts.tr("Release"),
    'stage_download': lambda: ToolMessageTexts.tr("Download"),
    'stage_signature': lambda: ToolMessageTexts.tr("Signature"),
    'stage_setup': lambda: ToolMessageTexts.tr("Setup"),
    'stage_probe': lambda: ToolMessageTexts.tr("Function check"),
    'ghostscript_not_newer': lambda: ToolMessageTexts.tr("No newer Ghostscript version available."),
    #: %1 is the version.
    'ghostscript_plan': lambda: ToolMessageTexts.tr("Ghostscript %1 is installed as a standalone program from the official Artifex releases. License: GNU AGPL. The publisher signature of Artifex Software is checked before the start. The Windows setup runs with /S."),
    #: %1 and %2 are megabytes.
    'download_progress': lambda: ToolMessageTexts.tr("Downloading: %1 MB of %2 MB"),
    'checking_signature': lambda: ToolMessageTexts.tr("Checking the signature"),
    'installer_changed': lambda: ToolMessageTexts.tr("The Ghostscript installation file was changed after the signature check."),
    'installing_admin': lambda: ToolMessageTexts.tr("Installing (administrator rights) · Windows asks for administrator rights"),
    'ghostscript_setup_failed': lambda: ToolMessageTexts.tr("Ghostscript setup did not complete successfully."),
    'function_check': lambda: ToolMessageTexts.tr("Function check"),
    'ghostscript_unconfirmed': lambda: ToolMessageTexts.tr("The installed Ghostscript version is not confirmed."),
    'release_no_asset': lambda: ToolMessageTexts.tr("The official release contains no unambiguously checkable w64 file."),
    'download_target': lambda: ToolMessageTexts.tr("Unexpected Ghostscript download target."),
    'download_source': lambda: ToolMessageTexts.tr("Unknown Ghostscript source."),
    'download_timeout': lambda: ToolMessageTexts.tr("Downloading: time limit of four minutes reached."),
    'download_too_large': lambda: ToolMessageTexts.tr("The Ghostscript download exceeds the confirmed size."),
    'download_incomplete': lambda: ToolMessageTexts.tr("The Ghostscript download is incomplete."),
    'signature_unreadable': lambda: ToolMessageTexts.tr("The signature could not be read (PowerShell output unreadable). Open the log."),
    'signature_invalid': lambda: ToolMessageTexts.tr("The Ghostscript signature is invalid or the publisher is not Artifex Software. Installation blocked."),
    # Removal
    'app_folder_missing': lambda: ToolMessageTexts.tr("Application folder not available."),
    'paddle_unmanaged': lambda: ToolMessageTexts.tr("No managed PaddleOCR runtime detected."),
    'paddle_foreign': lambda: ToolMessageTexts.tr("Foreign PaddleOCR runtimes are not removed."),
    'paddle_receipt': lambda: ToolMessageTexts.tr("The ownership receipt of the runtime is not confirmed."),
    'paddle_extra_manual': lambda: ToolMessageTexts.tr("Additional foreign files in the runtime. Manual check required."),
    'paddle_no_inventory': lambda: ToolMessageTexts.tr("This older runtime has no complete file receipt of its own. No automatic removal."),
    'paddle_extra': lambda: ToolMessageTexts.tr("Additional foreign files in the runtime. No removal."),
    'paddle_changed': lambda: ToolMessageTexts.tr("Changed files in the runtime. No automatic removal."),
    'not_installed_confirmed': lambda: ToolMessageTexts.tr("No installed component confirmed."),
    'remove_winget': lambda: ToolMessageTexts.tr("Remove the program usable system-wide through the unambiguously mapped Windows package manager. Other applications may need it as well. Settings and separate language models are kept. Administrator rights may be required; canceling in the Windows setup ends the uninstallation."),
    'remove_uv': lambda: ToolMessageTexts.tr("Remove only the isolated OCRmyPDF tool environment newly set up by this app. App Python, foreign environments, Tesseract and separate language models are kept. Shared packages are not removed wholesale."),
    'remove_paddle': lambda: ToolMessageTexts.tr("Remove this own isolated PaddleOCR runtime including its own packages and models. Foreign Python environments and models are kept. The automatic choice can use Tesseract afterwards."),
    'remove_windows': lambda: ToolMessageTexts.tr("No safe removal of our own confirmed. Open the Windows program management and manage the vendor installation there yourself."),
    'remove_windows_action': lambda: ToolMessageTexts.tr("Open the Windows program management through the explicit action in the window."),
    'removal_changed': lambda: ToolMessageTexts.tr("The installation has changed. Check and confirm the uninstallation again."),
    'uninstalling_confirmed': lambda: ToolMessageTexts.tr("Uninstalling the confirmed component"),
    'checking_installation': lambda: ToolMessageTexts.tr("Checking the actual installation state"),
    'removal_check_windows': lambda: ToolMessageTexts.tr("Check the actual Windows installation state. Settings and documents are kept."),
    'runtime_removed': lambda: ToolMessageTexts.tr("The selected own generation was removed. Another active generation is kept; reset the OCR choice to Automatic."),
    'removal_verified': lambda: ToolMessageTexts.tr("Removal verified. Settings and separate language models are kept."),
    # Checks and jobs of the window
    'ghostscript_unchecked': lambda: ToolMessageTexts.tr("Ghostscript not function-checked yet"),
    'changed_during_check': lambda: ToolMessageTexts.tr("The program or models were changed during the check."),
    'function_check_unavailable': lambda: ToolMessageTexts.tr("The function check is not available for this program detection."),
    'path_not_saved': lambda: ToolMessageTexts.tr("The program was recognized; the program path could not be saved."),
    #: %1 is the message of the removal.
    'engine_reset': lambda: ToolMessageTexts.tr("%1 Active OCR engine reset to Automatic."),
    'removed_unsaved': lambda: ToolMessageTexts.tr("Component removed. Changed settings could not be saved; check the OCR choice."),
    'stop_windows_setup': lambda: ToolMessageTexts.tr("Please end or cancel a Windows setup already started in its own window."),
    'synthetic_function_check': lambda: ToolMessageTexts.tr("Synthetic function check"),
    'check_tesseract_first': lambda: ToolMessageTexts.tr("Check the Tesseract installation first."),
    'set_up_tesseract_first': lambda: ToolMessageTexts.tr("Set up and check Tesseract before installing models."),
    'no_download_source': lambda: ToolMessageTexts.tr("A confirmed download source is missing for custom language codes."),
    'models_unreadable': lambda: ToolMessageTexts.tr("New models are not completely readable. The previous setting is kept."),
    'action_failed': lambda: ToolMessageTexts.tr("The action could not be completed. Check the settings and Windows access."),
}


def note(key, *values):
    """A message key with its values, as `ToolInfo.message` and progress reports store it."""
    if key not in MESSAGES:
        raise KeyError(key)
    return SEPARATOR.join((key, *(str(value).replace(SEPARATOR, NESTED) for value in values)))


def is_message(value):
    return isinstance(value, str) and value.partition(SEPARATOR)[0] in MESSAGES


def message_key(value):
    """The key of a stored message, '' for other texts."""
    return value.partition(SEPARATOR)[0] if is_message(value) else ''


def message_text(value):
    """Displayed text of a stored message; call it in the GUI thread. Other texts stay as they are."""
    if not is_message(value):
        return value or ''
    key, *values = value.split(SEPARATOR)
    text = MESSAGES[key]()
    for index in range(len(values), 0, -1):
        part = values[index - 1].replace(NESTED, SEPARATOR)
        if key == 'download_progress':
            try:
                part = number(part, None)
            except InvalidOperation:
                pass
        text = text.replace(f'%{index}', message_text(part) if is_message(part) else part)
    return text


class ToolError(ConfigurationError):
    """A refusal of a provider; `note` travels to the window, which translates it."""

    def __init__(self, key, *values):
        self.note = note(key, *values)
        super().__init__(lambda: message_text(self.note))


def refusal(message):
    """The error for a stored message: a key keeps its values, other texts stay as they are."""
    if is_message(message):
        error = ToolError.__new__(ToolError)
        error.note = message
        ConfigurationError.__init__(error, lambda: message_text(message))
        return error
    return ConfigurationError(message)
