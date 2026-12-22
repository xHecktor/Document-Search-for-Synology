"""Errors contain safe messages, never request bodies or server-provided text."""

import re

from PySide6.QtCore import QObject


class ErrorTexts(QObject):
    pass


_PLACEHOLDER = re.compile(r"%(\d+)")


def worker_error_text(language, message):
    """Render a worker error in the interface language carried by its job."""
    from PySide6.QtCore import QCoreApplication

    from .i18n import LANGUAGES, using_language

    if language not in (*LANGUAGES, "pseudo"):
        language = None
    app = QCoreApplication.instance()
    if app is None:
        if language is None:
            return message()
        app = QCoreApplication([])
    with using_language(app, language):
        return message()


def deferred(source, *values):
    """Message translated when it is shown: ``source()`` returns the translated text.

    ``%1``, ``%2`` … in it are replaced by ``values`` afterwards, in one pass, so a value
    that contains ``%2`` stays as it is. Values are kept as objects and turned into text
    when the message is shown, so a nested error is translated then as well.
    """

    def text():
        def value(match):
            index = int(match.group(1))
            return str(values[index - 1]) if 0 < index <= len(values) else match.group(0)

        return _PLACEHOLDER.sub(value, source())

    return text


class SearchError(Exception):
    """A message may be a callable that returns the text in the current language.

    Messages from ``document_search.search`` are translated when they are shown,
    not when the error is raised.
    """

    def __str__(self):
        message = self.args[0] if len(self.args) == 1 else None
        return message() if callable(message) else super().__str__()


class ConfigurationError(SearchError):
    pass


class TransportError(SearchError):
    def __init__(self, message, *, retryable=False, kind="network", status=None):
        self.kind = kind
        self.status = status
        self.retryable = retryable
        super().__init__(message)


class ProtocolError(SearchError):
    pass


class AuthenticationError(SearchError):
    def __init__(self, code: int):
        self.code = code
        messages = {
            400: lambda: ErrorTexts.tr("User name or password is invalid."),
            401: lambda: ErrorTexts.tr("The DSM account is disabled."),
            402: lambda: ErrorTexts.tr("DSM refuses the sign-in for this application session (code 402). Check the application permissions."),
            403: lambda: ErrorTexts.tr("A two-factor code is required."),
            404: lambda: ErrorTexts.tr("The two-factor code is invalid. Enter a new code."),
            406: lambda: ErrorTexts.tr("The two-factor sign-in could not be completed."),
            407: lambda: ErrorTexts.tr("The DSM sign-in was blocked. Check DSM."),
        }
        super().__init__(
            #: %1: DSM error code
            messages.get(code, deferred(lambda: ErrorTexts.tr("DSM sign-in failed (code %1)."), code))
        )


class SessionExpired(SearchError):
    def __init__(self, code=None):
        self.code = code
        super().__init__(lambda: ErrorTexts.tr("The DSM session has expired. Sign in again."))


class ApiError(SearchError):
    def __init__(self, code: int):
        self.code = code
        #: %1: DSM error code
        super().__init__(deferred(lambda: ErrorTexts.tr("DSM search request failed (code %1)."), code))


class CredentialError(SearchError):
    pass


class UserCancelled(SearchError):
    def __init__(self):
        super().__init__(lambda: ErrorTexts.tr("Sign-in cancelled."))
