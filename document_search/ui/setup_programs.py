"""Deferred optional program setup, using the existing confirmed provider actions."""
from PySide6.QtCore import QObject,QTimer,Signal
from .message_dialog import MessageBox
from ..external_tools import NAMES
from ..tool_states import has_status
from ..setup_extras import ORDER,tesseract_ready
SETUP_ORDER=(*ORDER,'ghostscript')


class SetupPrograms(QObject):
    changed=Signal()
    def __init__(self,window):
        super().__init__(window);self.window=window;self.selected=set()
        self.running=False;self.current=None;self.queue=[];self.outcomes={};self.uv_repeated=set()
        self.timer=QTimer(self);self.timer.setInterval(100);self.timer.timeout.connect(self.tick)

    def refresh(self):self.changed.emit()

    def start(self):
        if self.running or self.window.tool_updates.busy or self.window.closing:return
        self.outcomes={}
        selected=[key for key in SETUP_ORDER if key in self.selected]
        if 'ocrmypdf' in selected and 'tesseract' not in selected and not tesseract_ready(self.window.tool_updates.states['tesseract']):
            answer=MessageBox.question(self.window,'Tesseract erforderlich',
                'OCRmyPDF benötigt Tesseract mit Deutsch und Englisch. Tesseract ebenfalls ausdrücklich zur Auswahl hinzufügen? Ohne Freigabe bleibt OCRmyPDF offen.',
                MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)
            if answer==MessageBox.StandardButton.Yes:
                self.selected.add('tesseract');selected=[key for key in SETUP_ORDER if key in self.selected]
            else:
                selected.remove('ocrmypdf')
                self.outcomes['ocrmypdf']='Offen: Tesseract wurde nicht freigegeben.'
        self.queue=selected;self.current=None;self.uv_repeated.clear();self.running=True
        self.refresh();self.timer.start();self.tick()

    def tick(self):
        if not self.running:return
        controller=self.window.tool_updates
        if self.window.closing:self.stop();return
        if self.current:
            key=self.current
            if any(context[0]==key for context in controller.contexts.values()):return
            info=controller.states[key]
            if key in {'ocrmypdf','paddleocr'} and has_status(info,'uv_ready','uv_present') and key not in self.uv_repeated:
                self.uv_repeated.add(key);controller.request(key);return
            self.outcomes[key]=('Eingerichtet: ' if info.functional else 'Offen: ')+info.status+(' · '+info.version if info.version else '')+('. '+info.message if info.message else '')
            self.current=None
        while self.queue:
            key=self.queue.pop(0);info=controller.states[key]
            if key=='ocrmypdf' and not tesseract_ready(controller.states['tesseract']):
                self.outcomes[key]='Offen: Tesseract mit Deutsch und Englisch ist noch nicht bestätigt.';continue
            if info.installed and info.validated:
                self.outcomes[key]='Bereits vorhanden: '+info.version+' · '+info.status;continue
            if info.action:
                self.current=key;controller.request(key);self.render_summary();return
            self.outcomes[key]='Offen: '+info.status+('. '+info.message if info.message else '')
        self.running=False;self.timer.stop();self.render_summary();self.refresh()

    def render_summary(self):
        lines=[NAMES[key]+': '+self.outcomes[key] for key in SETUP_ORDER if key in self.outcomes]
        if self.running and self.current:lines.append(NAMES[self.current]+': Vorgang läuft. Fortschritt in der Tabelle.')
        if not lines:lines=['Keine Programme ausgewählt. Die Kernanwendung bleibt nutzbar.']
        self.summary_text=('Zwischenstand\n' if self.running else 'Endübersicht\n')+'\n'.join(lines)
        self.window.status.setText(self.summary_text)
        self.changed.emit()

    def stop(self):
        if self.current:
            self.window.tool_updates.cancel(self.current)
            self.outcomes[self.current]='Offen: weitere Schritte gestoppt. Ein bereits gestartetes Windows-Setup bitte dort beenden oder abbrechen.'
        for key in self.queue:self.outcomes[key]='Offen: nicht gestartet.'
        self.queue=[];self.current=None;self.running=False;self.timer.stop();self.render_summary();self.refresh()

