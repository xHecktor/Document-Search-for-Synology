"""Session states of the sign-in manager: language-neutral keys.

The UI translates them via `ui.main.connection.connection_presentation`.
"""
from ..config.legacy_names import SESSION_STATES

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



def state_code(value):
    """Key of a session state; old German values are read too."""
    value = SESSION_STATES.get(value, value)
    return value if value in STATES else SIGNED_OUT
