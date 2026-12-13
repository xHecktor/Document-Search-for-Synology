"""Startbild-Prozess (Auftrag 42 Q-c, Entwurf 0453): ``main.py --startbild - [ordner]``.

Lädt nur ``QApplication`` und ``kit.StartScreen``. Liest Zeilen von der
Standardeingabe (Protokoll in ``document_search/startbild.py``) und endet bei
„fertig“, wenn der Kanal schließt oder der beobachtete Prozess nicht mehr läuft.
"""
import json
import os
import sys
import threading
from pathlib import Path

PID_TAKT_MS = 200
KANAL_ZU = '\x04'  # vom Lesethread: Kanal geschlossen


def _lesen(signal):
    """Zeilen von der Standardeingabe; am Ende ``KANAL_ZU``."""
    rest = b''
    while True:
        try:
            chunk = os.read(0, 4096)
        except OSError:
            chunk = b''
        if not chunk:
            break
        rest += chunk
        *lines, rest = rest.split(b'\n')
        for line in lines:
            signal.emit(line.decode('utf-8', 'replace').rstrip('\r'))
    signal.emit(KANAL_ZU)


def _antworten(values):
    try:
        os.write(1, (json.dumps(values, ensure_ascii=False) + '\n').encode('utf-8'))
    except OSError:
        pass


class Startbild:
    """Steuert ``kit.StartScreen`` nach den Zeilen des Kanals."""

    def __init__(self, app, ordner, *, version):
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QIcon

        from .. import startbild
        from .kit import StartScreen

        self.app = app
        self.ordner = ordner
        self.zeiten = startbild.zeiten_lesen(ordner) if ordner else {}
        self.mit_update = False
        self.aktuell = None
        self.verlauf = []
        self.beobachter = None
        self.beendet = False
        icon = QIcon(str(startbild.ROOT / 'Images' / 'app.png'))
        app.setWindowIcon(icon)
        self.screen = StartScreen('Document Search for Synology', f'Version {version}', icon=icon,
                                  steps=3, stall_after=startbild.STILLSTAND_S, hint=startbild.HINWEIS)
        self.position()
        self.pid_timer = QTimer(self.screen)
        self.pid_timer.setInterval(PID_TAKT_MS)
        self.pid_timer.timeout.connect(self.pid_pruefen)

    def position(self):
        """Mittig auf dem Bildschirm des letzten Fensters; Geometrie nur lesen."""
        from PySide6.QtCore import QPoint, QSettings
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtWidgets import QWidget

        target = None
        if self.ordner and (Path(self.ordner) / 'layout.ini').is_file():
            geometry = QSettings(str(Path(self.ordner) / 'layout.ini'), QSettings.Format.IniFormat).value('geometry')
            if geometry:
                probe = QWidget()
                try:
                    if probe.restoreGeometry(geometry):
                        target = QGuiApplication.screenAt(probe.geometry().center())
                finally:
                    probe.deleteLater()
        target = target or QGuiApplication.primaryScreen()
        if target is not None:
            area = target.availableGeometry()
            self.screen.move(area.center() - QPoint(self.screen.width() // 2, self.screen.height() // 2))

    def start(self):
        self.screen.start()
        self.pid_timer.start()

    def zeile(self, line):
        from .. import startbild

        if self.beendet:
            return
        command, _, rest = line.partition(' ')
        if line == KANAL_ZU:
            self.ende()
        elif command == 'pid' and rest.isdigit():
            if self.beobachter is not None:
                self.beobachter.schliessen()
            self.beobachter = startbild.Beobachter(int(rest))
            self.pid_pruefen()
        elif command == 'version' and rest:
            known = self.zeiten.get('version', '')
            if known and known != rest:
                self.screen.set_version(f'Version {rest} · neu installiert')
                self.screen.set_hint(startbild.HINWEIS_UPDATE)
            else:
                self.screen.set_version(f'Version {rest}')
        elif command == 'schritt':
            key, _, text = rest.partition(' ')
            self.schritt(key, text or startbild.TEXTE.get(key, ''))
        elif command == 'lebt':
            self.screen.beat()
        elif command == 'fertig':
            self.ende()
        elif command == 'zustand':
            _antworten(self.zustand())
        elif command == 'bild' and rest:
            ok = self.screen.grab().save(rest)
            _antworten({**self.zustand(), 'bild': Path(rest).name if ok else ''})

    def schritt(self, key, text):
        from .. import startbild

        if key not in startbild.SCHRITTE:
            return
        if key == 'update':
            self.mit_update = True
        active = [name for name in startbild.SCHRITTE if name != 'update' or self.mit_update]
        if key not in active or (self.aktuell in active and active.index(key) <= active.index(self.aktuell)):
            return
        self.aktuell = key
        self.verlauf.append(text)
        self.screen.steps = len(active)
        self.screen.set_step(active.index(key) + 1, text, startbild.erwartet(self.zeiten, key))

    def pid_pruefen(self):
        if self.beobachter is not None and not self.beobachter.laeuft():
            self.ende()

    def zustand(self):
        screen = self.screen
        geometry = screen.geometry()
        return dict(sichtbar=screen.isVisible(), titel=screen.windowTitle(), version=screen.version.text(),
                    schritt=screen.status.text(), zaehler=screen.counter.text(), balken=screen.bar.value(),
                    keine_rueckmeldung=screen.stall.isVisibleTo(screen), haenger_text=screen.stall.text(),
                    hinweis=screen.hint.text(), schritte=list(self.verlauf),
                    geometrie=[geometry.x(), geometry.y(), geometry.width(), geometry.height()],
                    beobachtet=self.beobachter.pid if self.beobachter else 0)

    def ende(self):
        if self.beendet:
            return
        self.beendet = True
        self.pid_timer.stop()
        if self.beobachter is not None:
            self.beobachter.schliessen()
        self.screen.finish()
        self.app.quit()


def run(args):
    """Einstieg ``main.py --startbild <kanal> [<einstellungsordner>]``; Kanal ``-`` ist stdin."""
    from .. import startbild

    if not 1 <= len(args) <= 2 or args[0] != startbild.KANAL_STDIN:
        return 2
    from PySide6.QtCore import QObject, QStandardPaths, Signal
    from PySide6.QtWidgets import QApplication

    from .. import __version__

    class Kanal(QObject):
        zeile = Signal(str)

    app = QApplication(sys.argv[:1])
    from ..i18n_language import application_language, install_compiled_catalog

    install_compiled_catalog(app, application_language())
    app.setApplicationName('Synology-Document-Search')
    app.setOrganizationName('SynologyDocumentSearch')
    ordner = args[1] if len(args) == 2 else QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppLocalDataLocation)
    bild = Startbild(app, ordner, version=__version__)
    kanal = Kanal()
    kanal.zeile.connect(bild.zeile)
    threading.Thread(target=_lesen, args=(kanal.zeile,), name='startbild-kanal', daemon=True).start()
    bild.start()
    app.exec()
    # Der Lesethread steht in os.read; ohne Aufräumen beenden (nichts zu sichern).
    os._exit(0)
