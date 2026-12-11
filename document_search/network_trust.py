"""Use operating-system HTTPS trust once; explicit NAS CA contexts stay explicit."""
import socket
import ssl
import urllib.error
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
    if status in (403,429):reason='GitHub begrenzt Abfragen; in etwa einer Stunde erneut versuchen.'
    elif isinstance(cause,ssl.SSLCertVerificationError):reason='Zertifikat von github.com konnte nicht geprüft werden.'
    elif isinstance(cause,(TimeoutError,socket.timeout)):reason='Zeitüberschreitung bei der Verbindung zu GitHub.'
    elif status:reason=f'GitHub antwortet mit HTTP {status}.'
    else:reason='Netzwerk- oder Dateizugriff fehlgeschlagen.'
    return dict(cause=type(cause).__name__,http_status=status,reason=reason)
