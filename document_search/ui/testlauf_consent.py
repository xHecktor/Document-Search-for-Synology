"""Human approval precedes credentials, service creation and all NAS access."""
from PySide6.QtCore import QObject, QTimer
from .message_dialog import MessageDialog, StandardButton
from ..errors import ConfigurationError
from ..errors import deferred


class TestRunConsentTexts(QObject):
    pass


def consent_dialog(parent=None):
    box = MessageDialog(
        parent,
        TestRunConsentTexts.tr("Allow test run?"),
        TestRunConsentTexts.tr("A test run wants to control the app using your NAS session. Allow it?\n\nThe test run will stop if you do not confirm within 60 seconds. Only allow a test run you started yourself."),
        StandardButton.Yes | StandardButton.No,
        StandardButton.No,
        captions={
            StandardButton.Yes: TestRunConsentTexts.tr("Allow", "verb"),
            StandardButton.No: TestRunConsentTexts.tr("Cancel", "verb"),
        },
    )
    box.setObjectName("testRunConsentDialog")
    return box


INVISIBLE_PLATFORMS=frozenset({'offscreen','minimal'})


def invisible_platform():
    """Name der Qt-Plattform, wenn sie kein sichtbares Fenster zeigt (Auftrag 44 K6), sonst ''.

    Befund 09.12.: ``QT_QPA_PLATFORM=offscreen`` aus einem Modullauf blieb in der Shell stehen; drei Starts
    von ``--testlauf`` warteten 60 s auf ein unsichtbares Bestätigungsfenster."""
    import os
    from PySide6.QtGui import QGuiApplication
    names=[os.environ.get('QT_QPA_PLATFORM','').split(':',1)[0].strip().casefold()]
    if QGuiApplication.instance() is not None:names.append(QGuiApplication.platformName().casefold())
    return next((name for name in names if name in INVISIBLE_PLATFORMS),'')


def ask_permission(parent=None):
    platform=invisible_platform()
    if platform:
        #: %1: platform
        raise ConfigurationError(deferred(lambda: TestRunConsentTexts.tr("Test run cancelled: the Qt platform “%1” (QT_QPA_PLATFORM) shows no window, the confirmation would be invisible. Start in a new PowerShell window without QT_QPA_PLATFORM."), platform))
    box=consent_dialog(parent)
    timer=QTimer(box);timer.setSingleShot(True);timer.timeout.connect(box.reject)
    timer.start(60000)
    box.exec()
    result=box.chosen
    timer.stop()
    box.deleteLater()
    return result==StandardButton.Yes


def require_permission(config):
    if not config.testlauf_enabled:
        raise ConfigurationError(lambda: TestRunConsentTexts.tr("The test run interface is locked. Allow it explicitly under Settings → Diagnosis and development."))
    if not ask_permission():
        raise ConfigurationError(lambda: TestRunConsentTexts.tr("The test run was not confirmed or the confirmation period has expired."))
