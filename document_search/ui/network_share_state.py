"""Line "In Windows" and the box "Connect at program start" of the network shares window (task 43 D3).

Split from ``network_shares_dialog`` to keep that file within its size limit; the dialog mixes it in.
"""
from PySide6.QtCore import QObject,QSignalBlocker

from ..drive.windows_shares import server_of
from ..drive import share_autoconnect as autoconnect


class NetworkShareStateTexts(QObject):
    pass


class ShareStateMixin:
    """Needs ``config``, ``autostart``, ``autostart_box``, ``autostart_note``, ``action_pending`` and the
    dialog's ``account_label``, ``address_value``, ``prefix``, ``mapping_rows``, ``foreign_connection`` and
    ``selected_connection``."""

    def windows_text(self,row):
        """Zeile „In Windows“: (Zustand, Wort, Detail); nie ein Pfad (Runde nach 0460g, 5a/5e).

        „nicht verbunden“: Windows hat die Verbindung gespeichert, seit dem Start aber nicht
        hergestellt (rotes X). „nicht erreichbar“ erst nach einem gescheiterten Verbinden.
        """
        local=row.local if row else ''
        if row and not row.connected:
            failure=autoconnect.failure_for(row.remote,row.local)
            art=failure.get('art','erreichbarkeit') if failure else ''
            #: %1 drive letter.
            unreachable=NetworkShareStateTexts.tr("not reachable (%1)").replace('%1',local) if local else NetworkShareStateTexts.tr("not reachable")
            #: %1 drive letter.
            disconnected=NetworkShareStateTexts.tr("not connected (%1)").replace('%1',local) if local else NetworkShareStateTexts.tr("not connected")
            # Runde nach 0461b (6b): nur Erreichbarkeitsfehler heißen „nicht erreichbar“.
            if art=='erreichbarkeit':return 'error',unreachable,autoconnect.failure_text(failure)
            #: %1 drive letter.
            if art=='anmeldung':return 'error',(NetworkShareStateTexts.tr("not connected (%1) · sign-in needed").replace('%1',local) if local else NetworkShareStateTexts.tr("not connected · sign-in needed")),autoconnect.failure_text(failure)
            if failure:return 'error',disconnected,autoconnect.failure_text(failure)
            return 'error',disconnected,NetworkShareStateTexts.tr("saved, not connected since Windows started")
        if row:
            #: %1 drive letter.
            route=NetworkShareStateTexts.tr("connected through %1").replace('%1',row.local) if row.local else NetworkShareStateTexts.tr("connected without drive")
            #: %1 server name, %2 account name.
            return 'ready',route,NetworkShareStateTexts.tr("to %1 as %2").replace('%2',self.account_label()).replace('%1',server_of(row.remote))
        address=self.address_value()
        #: %1 server name of the NAS.
        return 'neutral',NetworkShareStateTexts.tr("not connected"),(NetworkShareStateTexts.tr("“Connect” uses %1").replace('%1',address) if address and self.prefix() else '')
    def connection_mapping(self,row):
        """NAS-Ordner, der über diese Verbindung als Speicherort genutzt wird, oder ``''``."""
        if not row:return ''
        remote=row.remote.rstrip('\\').casefold();local=(row.local or '').upper()
        for i,prefix,path in self.mapping_rows():
            folded=path.rstrip('\\').casefold()
            if folded==remote or folded.startswith(remote+'\\'):return prefix
            if local and (path.upper()==local or path.upper().startswith(local+'\\')):return prefix
        return ''
    def autostart_entries(self):
        return tuple(getattr(self.config,'share_autoconnect',()) or ())
    def update_autostart(self,row):
        """Kästchen „Beim Programmstart verbinden“ (Entwurf 0451e A/B, Marke 2/4)."""
        own=row if row and not self.foreign_connection(row) else None
        self.autostart_box.setVisible(bool(own))
        if not own:return
        mapped=self.connection_mapping(own)
        key=autoconnect.key_of(own.remote,own.local)
        chosen=any(autoconnect.key_of(remote,local)==key for remote,local in self.autostart_entries())
        with QSignalBlocker(self.autostart):self.autostart.setChecked(bool(mapped or chosen))
        self.autostart.setEnabled(not mapped and self.action_pending is None)
        #: %1 NAS folder of the storage location.
        self.autostart_note.setText(NetworkShareStateTexts.tr("Used as a storage location (%1) and therefore always connected.").replace('%1',mapped) if mapped else '')
        self.autostart_note.setVisible(bool(mapped))
    def autostart_clicked(self,checked):
        row=self.selected_connection()
        if row is None or self.connection_mapping(row):return
        key=autoconnect.key_of(row.remote,row.local)
        entries=[(remote,local) for remote,local in self.autostart_entries() if autoconnect.key_of(remote,local)!=key]
        if checked:entries.append((row.remote.rstrip('\\'),(row.local or '').upper()))
        self.persist_autostart(tuple(entries))
    def persist_autostart(self,entries):
        """Je Konto in den Einstellungen der App speichern (wie die bestätigten Adressen)."""
        from .share_autostart import persist_choice
        persist_choice(self,entries)
