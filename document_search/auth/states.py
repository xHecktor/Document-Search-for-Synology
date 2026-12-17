"""Session states of the sign-in manager: language-neutral keys.

The UI translates them via `ui.main.connection.connection_presentation`.
"""

CONNECTED = 'connected'
SIGNED_OUT = 'signed_out'
LOGGED_OUT = 'logged_out'
CHECKING = 'checking'
CHECKING_SESSION = 'checking_session'
REAUTHENTICATING = 'reauthenticating'
EXPIRED = 'expired'
OFFLINE = 'offline'
PASSWORD_REJECTED = 'password_rejected'

STATES = frozenset({CONNECTED, SIGNED_OUT, LOGGED_OUT, CHECKING, CHECKING_SESSION,
                    REAUTHENTICATING, EXPIRED, OFFLINE, PASSWORD_REJECTED})

# German display texts that earlier releases used as states; read only.
LEGACY_STATES = {
    'Verbunden': CONNECTED,
    'Anmeldung erforderlich': SIGNED_OUT,
    'Abgemeldet': LOGGED_OUT,
    'Verbindung wird geprüft': CHECKING,
    'Sitzung wird geprüft': CHECKING_SESSION,
    'Wiederanmeldung läuft': REAUTHENTICATING,
    'Sitzung abgelaufen': EXPIRED,
    'DSM nicht erreichbar': OFFLINE,
    'Kennwort abgelehnt': PASSWORD_REJECTED,
}


def state_code(value):
    """Key of a session state; old German values are read too."""
    value = LEGACY_STATES.get(value, value)
    return value if value in STATES else SIGNED_OUT
