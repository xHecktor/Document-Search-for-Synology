"""Errors contain safe messages, never request bodies or server-provided text."""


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
            400: "Benutzername oder Passwort ist ungültig.",
            401: "Das DSM-Konto ist deaktiviert.",
            402: "DSM verweigert die Anmeldung für diese Anwendungssitzung (Code 402). Bitte die Anwendungsberechtigungen prüfen.",
            403: "Ein Zwei-Faktor-Code ist erforderlich.",
            404: "Der Zwei-Faktor-Code ist ungültig. Bitte einen neuen Code eingeben.",
            406: "Die Zwei-Faktor-Anmeldung konnte nicht abgeschlossen werden.",
            407: "Die DSM-Anmeldung wurde blockiert. Bitte DSM prüfen.",
        }
        super().__init__(
            messages.get(code, f"DSM-Anmeldung fehlgeschlagen (Code {code}).")
        )


class SessionExpired(SearchError):
    def __init__(self, code=None):
        self.code = code
        super().__init__("Die DSM-Sitzung ist abgelaufen. Bitte erneut anmelden.")


class ApiError(SearchError):
    def __init__(self, code: int):
        self.code = code
        super().__init__(f"DSM-Suchanfrage fehlgeschlagen (Code {code}).")


class CredentialError(SearchError):
    pass


class UserCancelled(SearchError):
    def __init__(self):
        super().__init__("Anmeldung abgebrochen.")
