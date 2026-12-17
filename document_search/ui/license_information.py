"""Local license text, including the optional installed dictionary's license."""
from .kit import Tabs, TextArea
from pathlib import Path
from PySide6.QtCore import QObject, QUrl
from PySide6.QtWidgets import QDialog
from .theme import set_margins
from .kit import Section,Button,ButtonRow
from .dialog_kit import dialog_layout,section as content_section

class LicenseTexts(QObject):
    pass


class LicenseInformation(QDialog):
    from .latency import measured_open

    @measured_open('lizenzen')
    def __init__(self,parent=None,*,dictionary=None):
        super().__init__(parent);self.setWindowTitle(LicenseTexts.tr("License information"))
        layout=dialog_layout(self);section=content_section(layout,LicenseTexts.tr("License texts"),expand=True);self.tabs=Tabs();section.add(self.tabs,1)
        root=Path(__file__).resolve().parents[2]/'licenses'
        for path in sorted(root.glob('*.txt')):
            if path.stat().st_size<=2*1024*1024:self.add_text(path.name,path.read_text(encoding='utf-8',errors='replace'))
        if dictionary and dictionary.license_path.exists():
            self.add_text('OpenThesaurus',dictionary.license_path.read_text(encoding='utf-8'))
        hunspell_notes=root/'hunspell'/'README.md'
        if hunspell_notes.exists():
            # Part S9: bundled Hunspell DLLs with their license texts.
            texts=[hunspell_notes.read_text(encoding='utf-8')]+[path.name+'\n\n'+path.read_text(encoding='utf-8',errors='replace')
                                                         for path in sorted((root/'hunspell').glob('*')) if path.name!='README.md']
            self.add_text(LicenseTexts.tr("Hunspell (spelling)"),'\n\n'.join(texts))
        if dictionary:
            from ..search.mythes import language_name
            from ..search import wordlists
            from .main.spelling_setup import wordlist_base

            notices=sorted(wordlists.lists_folder(wordlist_base(dictionary)[0]).glob('*.LICENSE.txt'))
            if notices:
                # Part S3: downloaded word lists (FrequencyWords, CC BY-SA 4.0) like OpenThesaurus.
                self.add_text(LicenseTexts.tr("Word lists (FrequencyWords)"),'\n\n'.join(path.read_text(encoding='utf-8',errors='replace')
                                                                       for path in notices))

            for code in dictionary.translation_languages():
                if metadata := dictionary.wikdict.metadata(code):
                    stamp, license_text, origin = metadata
                    #: Tab title: %1 target language of the German WikDict dictionary.
                    self.add_text(LicenseTexts.tr("WikDict German – %1").replace('%1', language_name(code)),
                                  #: %1 license, %2 origin, %3 installation date.
                                  LicenseTexts.tr("%1\n%2\nInstalled on %3").replace('%1', license_text)
                                  .replace('%2', origin).replace('%3', stamp))
            for thesaurus in dictionary.mythes:
                self.add_text(f'LibreOffice · {language_name(thesaurus.language, detail=True)}',
                              thesaurus.license_text() or LicenseTexts.tr("No separate license file found in the installed language pack."))
        self.add_text(LicenseTexts.tr("Ghostscript (separate program)"),
                      #: %1 and %2 are web addresses.
                      LicenseTexts.tr("Ghostscript by Artifex Software is licensed under the GNU AGPL. The app runs it as a separate program. Sources and license: %1 and %2")
                      .replace('%1','https://github.com/ArtifexSoftware/ghostpdl-downloads').replace('%2','https://www.gnu.org/licenses/agpl-3.0.html'))
        overview=root/'README.md'
        if overview.exists():self.add_text(LicenseTexts.tr("Sources and license files"),overview.read_text(encoding='utf-8'))
        project=root.parent/'LICENSE'
        if project.exists():self.add_text(LicenseTexts.tr("This app"),project.read_text(encoding='utf-8'))
        if not self.tabs.count():self.add_text(LicenseTexts.tr("Licenses"),LicenseTexts.tr("License texts are in the licenses subfolder of the app."))
        close=Button(LicenseTexts.tr("Close"));close.clicked.connect(self.close)
        files=Button(LicenseTexts.tr("Open all license files"))
        from .. import external
        files.clicked.connect(lambda:external.open_url(QUrl.fromLocalFile(str(root))))
        layout.addWidget(ButtonRow([files,close]))
        self.resize(850,650)
    def add_text(self,title,text):
        view=TextArea();view.setReadOnly(True);view.setPlainText(text);self.tabs.addTab(view,title)

def show_license_information(parent,dictionary=None):
    dialog=LicenseInformation(parent,dictionary=dictionary);parent.license_information=dialog;dialog.show();return dialog
