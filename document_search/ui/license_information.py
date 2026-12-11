"""Local license text, including the optional installed dictionary's license."""
from .kit import Tabs, TextArea
from pathlib import Path
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QDialog
from .theme import set_margins
from .kit import Section,Button,ButtonRow
from .dialog_kit import dialog_layout,section as content_section

class LicenseInformation(QDialog):
    from .latency import measured_open

    @measured_open('lizenzen')
    def __init__(self,parent=None,*,dictionary=None):
        super().__init__(parent);self.setWindowTitle('Lizenzinformationen')
        layout=dialog_layout(self);section=content_section(layout,'Lizenztexte',expand=True);self.tabs=Tabs();section.add(self.tabs,1)
        root=Path(__file__).resolve().parents[2]/'licenses'
        for path in sorted(root.glob('*.txt')):
            if path.stat().st_size<=2*1024*1024:self.add_text(path.name,path.read_text(encoding='utf-8',errors='replace'))
        if dictionary and dictionary.license_path.exists():
            self.add_text('OpenThesaurus',dictionary.license_path.read_text(encoding='utf-8'))
        hunspell_notes=root/'hunspell'/'README.md'
        if hunspell_notes.exists():
            # Teil S9: mitgelieferte Hunspell-DLLs mit ihren Lizenztexten.
            texts=[hunspell_notes.read_text(encoding='utf-8')]+[path.name+'\n\n'+path.read_text(encoding='utf-8',errors='replace')
                                                         for path in sorted((root/'hunspell').glob('*')) if path.name!='README.md']
            self.add_text('Hunspell (Rechtschreibung)','\n\n'.join(texts))
        if dictionary:
            from ..search.mythes import language_name
            from ..search import wordlists
            from .main.spelling_setup import wordlist_base

            notices=sorted(wordlists.lists_folder(wordlist_base(dictionary)[0]).glob('*.LICENSE.txt'))
            if notices:
                # Teil S3: geladene Wortlisten (FrequencyWords, CC BY-SA 4.0) wie OpenThesaurus.
                self.add_text('Wortlisten (FrequencyWords)','\n\n'.join(path.read_text(encoding='utf-8',errors='replace')
                                                                       for path in notices))

            for code in dictionary.translation_languages():
                if metadata := dictionary.wikdict.metadata(code):
                    stamp, license_text, origin = metadata
                    self.add_text(f'WikDict Deutsch – {language_name(code)}',
                                  f'{license_text}\n{origin}\nInstalliert am {stamp}')
            for thesaurus in dictionary.mythes:
                self.add_text(f'LibreOffice · {language_name(thesaurus.language, detail=True)}',
                              thesaurus.license_text() or 'Keine separate Lizenzdatei im installierten Sprachpaket gefunden.')
        self.add_text('Ghostscript (eigenständiges Programm)','Ghostscript von Artifex Software steht unter GNU AGPL. Die App ruft es als eigenständiges Programm auf. Quellen und Lizenz: https://github.com/ArtifexSoftware/ghostpdl-downloads und https://www.gnu.org/licenses/agpl-3.0.html')
        overview=root/'README.md'
        if overview.exists():self.add_text('Quellen und Lizenzdateien',overview.read_text(encoding='utf-8'))
        project=root.parent/'LICENSE'
        if project.exists():self.add_text('Diese App',project.read_text(encoding='utf-8'))
        if not self.tabs.count():self.add_text('Lizenzen','Lizenztexte im Unterordner licenses der App.')
        close=Button('Schließen');close.clicked.connect(self.close)
        files=Button('Alle Lizenzdateien öffnen')
        from .. import external
        files.clicked.connect(lambda:external.open_url(QUrl.fromLocalFile(str(root))))
        layout.addWidget(ButtonRow([files,close]))
        self.resize(850,650)
    def add_text(self,title,text):
        view=TextArea();view.setReadOnly(True);view.setPlainText(text);self.tabs.addTab(view,title)

def show_license_information(parent,dictionary=None):
    dialog=LicenseInformation(parent,dictionary=dictionary);parent.license_information=dialog;dialog.show();return dialog
