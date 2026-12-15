"""Presentation and background jobs for offline dictionaries."""
from dataclasses import replace

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QGridLayout, QSizePolicy, QWidget

from .deferred import submit
from .kit import CheckBox, tokens
from ..formatting import file_size
from ..search.mythes import language_name
from ..search.related_terms import DOWNLOAD_URL, date_label, iso_date
from ..search.wikdict import LICENSE, source_date



class SettingsDictionaryTexts(QObject):
    pass


def office_note():
    return SettingsDictionaryTexts.tr("Languages are installed and managed in LibreOffice.")


def pair_name(code):
    #: Translation dictionary from German into the language %1.
    return SettingsDictionaryTexts.tr("German – %1").replace('%1', language_name(code))


def state_text(key):
    """Words for a dictionary state key of ``Thesaurus.state()``."""
    texts = {
        'checking': lambda: SettingsDictionaryTexts.tr("Being checked"),
        'error': lambda: SettingsDictionaryTexts.tr("Error"),
        'ready': lambda: SettingsDictionaryTexts.tr("Ready"),
        'not_loaded': lambda: SettingsDictionaryTexts.tr("Not loaded"),
    }
    return texts[key]() if key in texts else key


def search_status(dictionary):
    """The dictionary line of the diagnosis."""
    if dictionary.installed():
        #: %1 is the date of the dictionary, as in "As of 05.03.2026".
        return SettingsDictionaryTexts.tr("Dictionary loaded, %1").replace('%1', date_label(dictionary.status()))
    return SettingsDictionaryTexts.tr("Dictionary not loaded")


def office_languages(dictionary):
    thesauri = {item.language for item in dictionary.mythes}
    # Teil Q12: auch gefundene, aber abgewählte (nicht vorbereitete) Rechtschreibsprachen.
    spelling = {item.language for item in dictionary.spelling} | set(getattr(dictionary, 'found_spelling', ()) or ())
    names = {}
    for package in sorted(thesauri | spelling):
        names.setdefault(package.split('-')[0], []).append(package)
    synonym_codes = {package.split('-')[0] for package in thesauri}
    return names, synonym_codes


LANGUAGE_COLUMN_WIDTH = 200


def choice_grid():
    widget = QWidget()
    # Teil W8 (09.12.): mehrzeilig wie ``CheckGroup(vertical=True)``. Abstand oben wie ein einzelnes
    # Kästchen in seiner Zeile, damit die Sprachen nicht an der Trennlinie kleben; die Bezeichnung
    # steht auf Höhe der ersten Zeile.
    widget.kit_multirow = True
    pad = max(0, (tokens.HEIGHT_CONTROL + tokens.SPACE_S - CheckBox('').sizeHint().height()) // 2)
    grid = QGridLayout(widget)
    grid.setContentsMargins(0, pad, 0, max(pad, tokens.SPACE_M))
    grid.setHorizontalSpacing(tokens.SPACE_XL)
    grid.setVerticalSpacing(tokens.SPACE_XS)
    for column in range(2):
        grid.setColumnMinimumWidth(column, LANGUAGE_COLUMN_WIDTH)
    grid.setColumnStretch(2, 1)
    return widget, grid


def search_options(form, dialog, dictionary, flow, *, staged=False):
    from .kit import Link, StatusLine
    status = dialog.dictionary_status = StatusLine()
    form.add_row(SettingsDictionaryTexts.tr("German dictionary"), status)
    synonyms, synonym_grid = choice_grid()
    form.add_row(SettingsDictionaryTexts.tr("Languages for synonyms and spelling"), synonyms, help_text=office_note())
    translations, translation_grid = choice_grid()
    link = dialog.dictionary_load = Link(SettingsDictionaryTexts.tr("WikDict, offline. Load and update under Programs and updates"))
    link.setWordWrap(True)
    link.clicked.connect(lambda: dialog.tabs.set_page('programs'))
    form.add_row(SettingsDictionaryTexts.tr("Translations"), translations, help_text=link)
    dialog.thesaurus_languages = {}
    dialog.translation_languages = {}

    def checkbox(choices, code, name, checked):
        if code not in choices:
            option = choices[code] = CheckBox(name)
            option.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            option.setChecked(checked)
            option.setProperty('initial_checked', checked)
            option.toggled.connect(dialog.update_dirty)
        return choices[code]

    def refresh_steps():
        if dictionary is None:
            status.set_state('neutral', state_text('not_loaded'))
            return
        names, synonym_codes = office_languages(dictionary)
        language_codes = set(names)
        if dictionary.installed():
            #: Source of the German dictionary; %1 is its date, as in "As of 05.03.2026".
            status.set_state('ready', state_text('ready'), SettingsDictionaryTexts.tr("OpenThesaurus, %1").replace('%1', date_label(dictionary.status())))
        elif 'de' in synonym_codes:
            german = next((item.language for item in dictionary.mythes if item.language == 'de-de'),
                          next(item.language for item in dictionary.mythes if item.language.split('-')[0] == 'de'))
            #: Source of the German dictionary; %1 is the language and region of the LibreOffice thesaurus.
            status.set_state('ready', state_text('ready'), SettingsDictionaryTexts.tr("LibreOffice, %1").replace('%1', language_name(german, detail=True).split(',')[0]))
        else:
            status.set_state('neutral', state_text('not_loaded'))
        installed_packages = {package for packages in names.values() for package in packages}
        for index, code in enumerate(sorted(language_codes - {'de'}, key=language_name)):
            enabled = code not in dialog.config.disabled_thesauri and any(
                package.split('-')[0] == code and package not in dialog.config.disabled_thesauri
                for package in installed_packages)
            option = checkbox(dialog.thesaurus_languages, code, language_name(code), enabled)
            synonym_grid.addWidget(option, index // 2, index % 2)
            option.show()
            yield
        for code, option in dialog.thesaurus_languages.items():
            option.setVisible(code in language_codes and code != 'de')
        pairs = dictionary.translation_languages()
        for index, code in enumerate(sorted(pairs, key=language_name)):
            loaded = code in dictionary.wikdict_status
            checked = loaded and code not in dialog.config.disabled_translations
            option = checkbox(dialog.translation_languages, code, pair_name(code), checked)
            if option.property('configured_checked') != checked:
                blocked = option.blockSignals(True)
                option.setChecked(checked)
                option.blockSignals(blocked)
            option.setProperty('configured_checked', checked)
            option.setProperty('loaded', loaded)
            option.setEnabled(loaded)
            translation_grid.addWidget(option, index // 2, index % 2)
            option.show()
            yield
        for code, option in dialog.translation_languages.items():
            option.setVisible(code in pairs)

        options = (*dialog.thesaurus_languages.values(), *dialog.translation_languages.values())
        width = max((option.sizeHint().width() for option in options), default=0)
        width = max(width, LANGUAGE_COLUMN_WIDTH)
        for grid in (synonym_grid, translation_grid):
            for column in range(2):
                grid.setColumnMinimumWidth(column, width)

    def refresh():
        for _ in refresh_steps():
            pass

    dialog._refresh_dictionary = refresh
    if flow is not None:
        from .lifetime import connect_for

        connect_for(dialog, flow.dictionary_changed, refresh)  # Runde L2: nicht über das Fenster hinaus
    if staged:
        return refresh_steps()
    refresh()


def translation_preference(dialog):
    loaded = {code for code, option in dialog.translation_languages.items()
              if option.property('loaded')}
    disabled = set(dialog.config.disabled_translations) - loaded
    disabled.update(code for code in loaded if not dialog.translation_languages[code].isChecked())
    return tuple(sorted(disabled))


def check_updates(owner, *, request_date=source_date):
    flow = owner.search_flow_part.related
    dictionary = owner._runtime.dictionary
    if dictionary.checking_updates:
        return
    dictionary.checking_updates = True
    opened = dictionary.status()
    pairs = {code: dictionary.wikdict_details.get(code) for code in dictionary.translation_languages()}

    def check(cancelled):
        try:
            available = iso_date(request_date(DOWNLOAD_URL))
        except OSError:
            available = ''
        results = {}
        for code, info in pairs.items():
            if cancelled.is_set():
                break
            date, update = dictionary.wikdict.check_update(code, info[2] if info else '', request_date)
            if date:
                results[code] = date, update
        return available, results

    def publish(data):
        dictionary.checking_updates = False
        available, pairs_found = data
        if opened == dictionary.status() and available:
            dictionary.open_available = available
            if dictionary.installed() and opened:
                updated = available > opened
                if updated:
                    dictionary.dictionary_updates.add('dictionary')
                else:
                    dictionary.dictionary_updates.discard('dictionary')
        for code, (date, update) in pairs_found.items():
            if dictionary.wikdict_details.get(code) == pairs[code]:
                dictionary.wikdict_available[code] = iso_date(date)
                if update:
                    dictionary.dictionary_updates.add(code)
                else:
                    dictionary.dictionary_updates.discard(code)
        flow.dictionary_changed.emit()

    def failed(_):
        dictionary.checking_updates = False
        flow.dictionary_changed.emit()

    submit(owner, 'dictionary_updates', check, publish, failed)


def repair_pairs(owner, current, candidates):
    for code, metadata in candidates.items():
        if current.get(code) == metadata:
            change_pair(owner, code, repair=True)


def change_pair(owner, code, *, remove=False, repair=False):
    dictionary = owner._runtime.dictionary
    if code in dictionary.wikdict_loading:
        return
    dictionary.wikdict_loading.add(code)
    flow = owner.search_flow_part.related
    flow.dictionary_changed.emit()

    def work(cancelled):
        if remove:
            dictionary.wikdict.remove(code)
            return None
        if repair:
            return dictionary.wikdict.reimport_if_needed(code, cancelled)
        dictionary.wikdict.install(code, cancelled)
        return dictionary.wikdict.details(code)

    def complete(info):
        dictionary.wikdict_loading.discard(code)
        dictionary.dictionary_updates.discard(code)
        if info:
            dictionary.wikdict_details[code] = info
            dictionary.wikdict_status[code] = info[0]
        else:
            dictionary.wikdict_details.pop(code, None)
            dictionary.wikdict_status.pop(code, None)
        if not repair:
            disabled = set(owner.config.disabled_translations)
            (disabled.discard if info else disabled.add)(code)
            config = replace(owner.config, disabled_translations=tuple(sorted(disabled)))
            try:
                owner._runtime.settings_store.save(config)
            except OSError:
                from .. import diagnostics
                diagnostics.event('dictionary_settings_save_failed', language=code)
            owner.config = config
            dictionary.disabled_translations = config.disabled_translations
            dialog = owner.settings_dialog
            if dialog is not None:
                dialog.config = replace(dialog.config, disabled_translations=config.disabled_translations)
        dictionary.invalidate_vocabulary()
        flow.dictionary_changed.emit()
        flow.store_changed()

    def failed(message):
        dictionary.wikdict_loading.discard(code)
        flow.dictionary_changed.emit()
        if repair:
            from .. import diagnostics
            diagnostics.event('wikdict_reimport_failed', name=code)
            return
        from .message_dialog import MessageBox
        MessageBox.warning(owner, SettingsDictionaryTexts.tr("WikDict"), message)

    submit(owner, 'wikdict_change', work, complete, failed)


def size_label(size):
    return file_size(size) if size else '–'
