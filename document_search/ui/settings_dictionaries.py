"""Presentation and background jobs for offline dictionaries."""
from dataclasses import replace

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QGridLayout, QSizePolicy, QWidget

from .deferred import submit
from .kit import CheckBox, tokens
from .theme import set_enabled
from ..formatting import file_size
from ..search.document_languages import DocumentLanguages, base_code
from ..search.mythes import language_name
from ..search.related_terms import DOWNLOAD_URL, OPEN_THESAURUS_LANGUAGE, THESAURUS_REGIONS, date_label, iso_date
from ..search.wikdict import LICENSE, source_date  # noqa: F401 (used by other modules)



class SettingsDictionaryTexts(QObject):
    pass


def office_note():
    return SettingsDictionaryTexts.tr("Languages are installed and managed in LibreOffice.")


def languages_note():
    return SettingsDictionaryTexts.tr("Applies to spelling, spellings and similar terms, not to the language of the app and not to text recognition (OCR).") + ' ' + office_note()


def last_language_reason():
    return SettingsDictionaryTexts.tr("At least one language must stay selected.")


def translations_reason():
    """Why the WikDict boxes are locked while German is not a language of the documents."""
    return SettingsDictionaryTexts.tr("The translations from WikDict always have German as one side. They work only if German is one of the languages of your documents; your selection is kept.")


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
    # Also spelling languages that were found but are not chosen (not prepared).
    spelling = {item.language for item in dictionary.spelling} | set(getattr(dictionary, 'found_spelling', ()) or ())
    names = {}
    for package in sorted(thesauri | spelling):
        names.setdefault(package.split('-')[0], []).append(package)
    synonym_codes = {package.split('-')[0] for package in thesauri}
    return names, synonym_codes


LANGUAGE_COLUMN_WIDTH = 200


def choice_grid():
    widget = QWidget()
    # Several lines like ``CheckGroup(vertical=True)``. Space above as for a single checkbox in its
    # row, so the languages do not stick to the separator line; the caption is level with the
    # first line.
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


def offered_languages(config, dictionary):
    """``[(code, chosen, dictionary found)]`` for the row of the document languages: the installed and the
    chosen languages, main language first, then by name."""
    names, _ = office_languages(dictionary)
    languages = DocumentLanguages(config.document_languages, config.disabled_thesauri,
                                  getattr(dictionary, 'spelling_region', None))
    german = {OPEN_THESAURUS_LANGUAGE}
    found = set(names) | (german if dictionary.installed() else set())
    always = german if languages.german else set()
    main = languages.main
    # A language whose packages are all switched off by region is not in use.
    return [(code, languages.selected(code) and (code in always or code not in names
                                                 or any(map(languages.selected, names[code]))), code in found)
            for code in sorted(set(names) | always | set(languages.chosen),
                               key=lambda code: (code != main, language_name(code)))]


def german_status(dictionary):
    """``(state, detail)`` of the row “German dictionary”."""
    if dictionary.installed():
        #: Source of the German dictionary; %1 is its date, as in "As of 05.03.2026".
        return 'ready', SettingsDictionaryTexts.tr("OpenThesaurus, %1").replace('%1', date_label(dictionary.status()))
    packages = [item.language for item in dictionary.mythes if base_code(item.language) == OPEN_THESAURUS_LANGUAGE]
    if packages:
        package = min(packages, key=lambda language: language != THESAURUS_REGIONS[OPEN_THESAURUS_LANGUAGE][0])
        #: Source of the German dictionary; %1 is the language and region of the LibreOffice thesaurus.
        return 'ready', SettingsDictionaryTexts.tr("LibreOffice, %1").replace('%1', language_name(package, detail='region'))
    return 'neutral', ''


def refresh_language_locks(dialog):
    """The last chosen language stays; without German the WikDict pairs are locked."""
    chosen = [option for option in dialog.thesaurus_languages.values()
              if not option.isHidden() and option.isChecked()]
    for option in dialog.thesaurus_languages.values():
        locked = chosen == [option]
        if option.isEnabled() == locked:
            set_enabled(option, not locked, last_language_reason())
    german = dialog.thesaurus_languages.get(OPEN_THESAURUS_LANGUAGE)
    blocked = german is not None and (german.isHidden() or not german.isChecked())
    for option in dialog.translation_languages.values():
        if option.property('loaded') and option.isEnabled() == blocked:
            set_enabled(option, not blocked, translations_reason())
    dialog.translations_note.setText(translations_reason() if blocked else '')
    dialog.translations_note.setVisible(blocked and bool(dialog.translation_languages))


def language_box(dialog, choices, code, name, checked):
    if code not in choices:
        option = choices[code] = CheckBox(name)
        option.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        option.setChecked(checked)
        option.setProperty('initial_checked', checked)
        option.toggled.connect(dialog.update_dirty)
        if choices is dialog.thesaurus_languages:
            option.toggled.connect(lambda *_: refresh_language_locks(dialog))
    return choices[code]


def document_language_steps(dialog, dictionary, grid):
    searching = getattr(dictionary, 'background', False) and not getattr(dictionary, 'sources_ready', True)
    offered = offered_languages(dialog.config, dictionary)
    for index, (code, chosen, found) in enumerate(offered):
        option = language_box(dialog, dialog.thesaurus_languages, code, language_name(code), chosen)
        if option.property('initial_checked') != chosen:  # saved since, or the dialog was opened again
            blocked = option.blockSignals(True)
            option.setChecked(chosen)
            option.blockSignals(blocked)
            option.setProperty('initial_checked', chosen)
        missing = not found and not searching
        set_enabled(option, True)  # own tooltip; ``refresh_language_locks`` locks again with the reason
        #: Chosen document language %1 without an installed dictionary.
        option.setText(SettingsDictionaryTexts.tr("%1 (no dictionary)").replace('%1', language_name(code))
                       if missing else language_name(code))
        option.setToolTip(SettingsDictionaryTexts.tr("No dictionary for this language was found. Install it in LibreOffice.") if missing else '')
        grid.addWidget(option, index // 2, index % 2)
        option.show()
        yield
    codes = {code for code, _, _ in offered}
    for code, option in dialog.thesaurus_languages.items():
        option.setVisible(code in codes)


def translation_steps(dialog, dictionary, grid):
    pairs = dictionary.translation_languages()
    for index, code in enumerate(sorted(pairs, key=language_name)):
        loaded = code in dictionary.wikdict_status
        checked = loaded and code not in dialog.config.disabled_translations
        option = language_box(dialog, dialog.translation_languages, code, pair_name(code), checked)
        if option.property('configured_checked') != checked:
            blocked = option.blockSignals(True)
            option.setChecked(checked)
            option.blockSignals(blocked)
        option.setProperty('configured_checked', checked)
        option.setProperty('loaded', loaded)
        option.setEnabled(loaded)
        grid.addWidget(option, index // 2, index % 2)
        option.show()
        yield
    for code, option in dialog.translation_languages.items():
        option.setVisible(code in pairs)
    grid.addWidget(dialog.translations_note, (len(pairs) + 1) // 2, 0, 1, 3)


def search_options(form, dialog, dictionary, flow, *, staged=False):
    from .kit import Hint, Link, StatusLine
    status = dialog.dictionary_status = StatusLine()
    form.add_row(SettingsDictionaryTexts.tr("German dictionary"), status)
    synonyms, synonym_grid = choice_grid()
    form.add_row(SettingsDictionaryTexts.tr("Languages of your documents"), synonyms, help_text=languages_note())
    translations, translation_grid = choice_grid()
    link = dialog.dictionary_load = Link(SettingsDictionaryTexts.tr("WikDict, offline. Load and update under Programs and updates"))
    link.setWordWrap(True)
    link.clicked.connect(lambda: dialog.tabs.set_page('programs'))
    form.add_row(SettingsDictionaryTexts.tr("Translations"), translations, help_text=link)
    dialog.thesaurus_languages = {}
    dialog.translation_languages = {}
    dialog.translations_note = Hint('')
    dialog.translations_note.hide()
    translation_grid.addWidget(dialog.translations_note, 0, 0, 1, 3)

    def refresh_steps():
        if dictionary is None:
            status.set_state('neutral', state_text('not_loaded'))
            return
        state, detail = german_status(dictionary)
        status.set_state(state, state_text('ready' if state == 'ready' else 'not_loaded'), detail)
        yield from document_language_steps(dialog, dictionary, synonym_grid)
        yield from translation_steps(dialog, dictionary, translation_grid)
        refresh_language_locks(dialog)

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

        connect_for(dialog, flow.dictionary_changed, refresh)  # not beyond the lifetime of the window
    if staged:
        return refresh_steps()
    refresh()


def reload_languages(dialog):
    """The retained dialog opens again: show the saved choice, without edits that were not saved."""
    if '_refresh_dictionary' not in dialog.__dict__:
        return
    for option in dialog.thesaurus_languages.values():
        option.setProperty('initial_checked', None)
    for option in dialog.translation_languages.values():
        option.setProperty('configured_checked', None)
    dialog._refresh_dictionary()


def language_preference(dialog):
    """``(document_languages, disabled_thesauri)`` to save; as stored while no box of the row was changed."""
    config = dialog.config
    changed = {code: option.isChecked() for code, option in dialog.thesaurus_languages.items()
               if not option.isHidden() and option.isChecked() != option.property('initial_checked')}
    if not changed:
        return config.document_languages, config.disabled_thesauri
    chosen = tuple(sorted(code for code, option in dialog.thesaurus_languages.items()
                          if not option.isHidden() and option.isChecked()))
    disabled = {code for code in config.disabled_thesauri if code.split('-')[0] not in changed}
    disabled.update(code for code, checked in changed.items() if not checked)
    return chosen, tuple(sorted(disabled))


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
