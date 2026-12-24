"""Use operating-system HTTPS trust once; explicit NAS CA contexts stay explicit."""
from PySide6.QtCore import QObject
import socket
import ssl
import urllib.error
class NetworkTrustTexts(QObject):
    pass


_configured=False


def configure_https():
    global _configured
    if not _configured:
        import truststore
        truststore.inject_into_ssl()
        _configured=True


def network_details(error):
    cause=getattr(error,'reason',error)
    if not isinstance(cause,BaseException):cause=error
    status=getattr(error,'code',0) if isinstance(error,urllib.error.HTTPError) else 0
    if status in (403,429):reason=NetworkTrustTexts.tr("GitHub limits requests; try again in about an hour.")
    elif isinstance(cause,ssl.SSLCertVerificationError):reason=NetworkTrustTexts.tr("The certificate of github.com could not be verified.")
    elif isinstance(cause,(TimeoutError,socket.timeout)):reason=NetworkTrustTexts.tr("The connection to GitHub timed out.")
    elif status:reason=NetworkTrustTexts.tr("GitHub responds with HTTP %1.").replace("%1",str(status))
    else:reason=NetworkTrustTexts.tr("Network or file access failed.")
    return dict(cause=type(cause).__name__,http_status=status,reason=reason)
