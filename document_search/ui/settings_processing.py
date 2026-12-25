"""Build processing rows once, in their final sections, yielding between rows."""
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QWidget, QHBoxLayout, QFileDialog
from ..formatting import megabytes, number
from .kit import Section, Form, Hint, Link, TextField, Button, CheckBox, Heading


class SettingsProcessingTexts(QObject):
    pass


def programs_link():
    return SettingsProcessingTexts.tr("Programs and updates")


def choose_folder_caption():
    return SettingsProcessingTexts.tr("Choose folder …")


def build_recognition(dialog, layout):
    config = dialog.config
    text = Section(SettingsProcessingTexts.tr("Text recognition")); layout.addWidget(text)
    form = Form(); text.add(form)
    from ..ocr.engines import CHOICES
    dialog.ocr_engine = dialog.choice(CHOICES, config.ocr_engine)
    # Enough space for the complete engine name, also in stacked forms.
    dialog.ocr_engine.setMaximumWidth(16777215)
    auto_help = Hint()
    def show_engine_rule():
        auto_help.setText(
            SettingsProcessingTexts.tr("Scans and rebuilding: PaddleOCR after a passed self-test, otherwise Tesseract. Text layer over unreadable text: Tesseract.")
            if dialog.ocr_engine.currentData() == 'auto' else ''
        )
    dialog.ocr_engine.currentIndexChanged.connect(show_engine_rule)
    show_engine_rule()
    form.add_row(SettingsProcessingTexts.tr("OCR engine"), dialog.ocr_engine, help_text=auto_help)
    yield
    from .ocr_languages import OcrLanguages
    dialog.ocr_languages = OcrLanguages(config.ocr_languages, parent=form,engine=config.ocr_engine)
    dialog.ocr_languages.manage_requested.connect(dialog.manage_ocr_languages)
    form.add_row(SettingsProcessingTexts.tr("OCR languages"), dialog.ocr_languages)
    window = dialog.parentWidget()
    def languages():
        if window is not None and getattr(window, 'closing', False): return
        states = window.tool_updates.states if window is not None and hasattr(window, 'tool_updates') else {}
        dialog.ocr_languages.set_engine(dialog.ocr_engine.currentData(), states)
    dialog.ocr_engine.currentIndexChanged.connect(languages)
    if window is not None and hasattr(window, 'tool_updates'):
        from .lifetime import connect_for

        connect_for(dialog, window.tool_updates.changed, languages)  # not beyond the lifetime of the window
        dialog.ocr_languages.proof_requested.connect(lambda code: window.tool_updates.language_selected(dialog.ocr_engine.currentData(), code))
    languages()
    yield
    dialog.ocr_default_mode = dialog.choice(((SettingsProcessingTexts.tr("Add to marked pages"), 'auto'), (SettingsProcessingTexts.tr("Recognize existing OCR again"), 'redo')), config.ocr_default_mode)
    dialog.ocr_mode_help = Hint()
    form.add_row(SettingsProcessingTexts.tr("Default for OCR jobs"), dialog.ocr_default_mode, help_text=dialog.ocr_mode_help)
    from ..ocr.options import mode_help
    def mode_changed():
        help_text = mode_help(dialog.ocr_default_mode.currentData())
        dialog.ocr_default_mode.setToolTip(help_text); dialog.ocr_mode_help.setText(help_text)
        dialog.refresh_ocr_options()
    dialog.ocr_default_mode.currentIndexChanged.connect(mode_changed)
    yield
    for name, caption, setting in (
        ('ocr_rotate_pages', SettingsProcessingTexts.tr("Orientation"), SettingsProcessingTexts.tr("Correct page orientation automatically")),
        ('ocr_deskew', SettingsProcessingTexts.tr("Deskew"), SettingsProcessingTexts.tr("Correct skew")),
        ('ocr_pdfa', 'PDF/A', SettingsProcessingTexts.tr("Output as PDF/A"))):
        control = dialog.make_check(setting, getattr(config, name)); setattr(dialog, name, control)
        if name == 'ocr_pdfa':
            dialog.ocr_option_status = Hint()
            programs = Link(programs_link()); programs.clicked.connect(lambda: dialog.tabs.set_page('programs'))
            form.add_row(caption, control, programs, help_text=dialog.ocr_option_status)
        else: form.add_row(caption, control)
        yield
    for name, caption, limits, suffix in (
        ('ocr_max_mb', SettingsProcessingTexts.tr("File size at most"), (1, 1024), ' MB'),
        #: Suffix of a number of seconds, with a leading space.
        ('ocr_timeout_seconds', SettingsProcessingTexts.tr("Time limit per file"), (30, 3600), SettingsProcessingTexts.tr(" seconds"))):
        control = dialog.number(getattr(config, name), *limits); control.setFixedWidth(120); control.setSuffix(suffix)
        setattr(dialog, name, control); form.add_row(caption, control)
        yield
    build_capacity(dialog, form, config)
    yield
    dialog.ocr_fallback = dialog.make_check(SettingsProcessingTexts.tr("Fall back visibly to Tesseract when PaddleOCR fails"), config.ocr_fallback)
    form.add_row('', dialog.ocr_fallback)
    dialog.ocr_status = Hint()
    # hidden-adapter: existing program checks write the OCR status; the status parts of the chosen programs are visible.
    dialog.ocr_status.setParent(dialog); dialog.ocr_status.hide()
    dialog.ocr_engine.currentIndexChanged.connect(dialog.refresh_ocr_options)
    if window is not None and hasattr(window, 'tool_updates'): window.tool_updates.changed.connect(dialog.refresh_ocr_options)
    mode_changed()
    yield


def build_placement(dialog, layout):
    placement = Section(SettingsProcessingTexts.tr("Storage of OCR results")); layout.addWidget(placement)
    placement.add(Hint(SettingsProcessingTexts.tr("Applies to “In this app”, ABBYY and other programs. In the OCR window the storage can be changed per job and reset to this default.")))
    from .ocr_placement import PlacementForm
    dialog.placement = PlacementForm(dialog.config, deferred=True)
    placement.add(dialog.placement)
    for _ in dialog.placement.build_steps(): yield
    dialog.placement.changed.connect(dialog.update_dirty)
    yield


def build_external(dialog, layout):
    config = dialog.config
    external = Section(SettingsProcessingTexts.tr("External OCR")); layout.addWidget(external)
    dialog.abbyy_page_reserve = dialog.number(config.abbyy_page_reserve, 1, 5000)
    from .processing_tasks import ProcessingTasks
    yield
    dialog.processing_tasks = ProcessingTasks(dialog, reserve_control=dialog.abbyy_page_reserve,deferred=True,parent=external.body)
    external.add(dialog.processing_tasks)
    yield
    for _ in dialog.processing_tasks.build_steps():yield
    for _ in dialog.processing_tasks.form.build_steps():yield
    yield
    dialog.processing_tasks.activate()
    yield
    other = Section(SettingsProcessingTexts.tr("Other programs"), flat=True); external.add(other)
    handoff = Form(); other.add(handoff)
    def folder_row(form, name, caption, placeholder=''):
        editor = TextField(getattr(config, name)); editor.setPlaceholderText(placeholder); setattr(dialog, name, editor)
        row = QWidget(); box = QHBoxLayout(row); box.setContentsMargins(0, 0, 0, 0); box.addWidget(editor, 1)
        choose = Button(choose_folder_caption()); box.addWidget(choose)
        choose.clicked.connect(lambda: editor.setText(QFileDialog.getExistingDirectory(dialog, caption, editor.text()) or editor.text()))
        form.add_row(caption, row)
    #: Placeholder: a folder below the user's documents.
    folder_row(handoff, 'external_ocr_directory', SettingsProcessingTexts.tr("Handoff folder"), SettingsProcessingTexts.tr("Documents/SDS-External-OCR"))
    yield
    dialog.external_ocr_structure = dialog.choice(((SettingsProcessingTexts.tr("Keep folder structure"), 'preserve'), (SettingsProcessingTexts.tr("All files in one folder"), 'flat')), config.external_ocr_structure)
    handoff.add_row(SettingsProcessingTexts.tr("Folder structure"), dialog.external_ocr_structure)
    external.add(Heading(SettingsProcessingTexts.tr("How the app recognizes finished PDFs"), level=2)); recognition = Form(); external.add(recognition)
    folder_row(recognition, 'external_ocr_result_directory', SettingsProcessingTexts.tr("Return folder"), SettingsProcessingTexts.tr("Same as handoff folder"))
    yield
    dialog.external_ocr_patterns = TextField(config.external_ocr_patterns)
    #: {name} is a placeholder the user types; keep it unchanged.
    recognition.add_row(SettingsProcessingTexts.tr("Result names"), dialog.external_ocr_patterns, help_text=SettingsProcessingTexts.tr("Separate with semicolons; {name} stands for the filename without .pdf."))
    dialog.external_ocr_recursive = CheckBox(SettingsProcessingTexts.tr("Also search subfolders of the return folder")); dialog.external_ocr_recursive.setChecked(config.external_ocr_recursive)
    external.add(dialog.external_ocr_recursive); external.add(Hint(SettingsProcessingTexts.tr("Default for new jobs; can be changed per job in the PDF check, step 3.")))
    yield


def build_saved_checks(dialog, layout):
    window = dialog.parentWidget()
    cache_section = Section(SettingsProcessingTexts.tr("Saved PDF checks")); layout.addWidget(cache_section)
    cache_form = Form(); cache_section.add(cache_form)
    dialog.pdf_audit_cache_limit = dialog.number(dialog.config.pdf_audit_cache_limit, 100, 100000)
    cache_form.add_row(SettingsProcessingTexts.tr("At most files"), dialog.pdf_audit_cache_limit)
    dialog.audit_cache_status = Hint(SettingsProcessingTexts.tr("Being checked …"))
    clear = Button(SettingsProcessingTexts.tr("Clear …")); cache_form.add_row(SettingsProcessingTexts.tr("Stock"), dialog.audit_cache_status, clear)
    def empty():
        from .message_dialog import MessageBox
        if MessageBox.question(dialog, SettingsProcessingTexts.tr("Delete saved PDF checks"), SettingsProcessingTexts.tr("Delete all saved PDF checks?"), MessageBox.StandardButton.Yes | MessageBox.StandardButton.No, MessageBox.StandardButton.No) != MessageBox.StandardButton.Yes: return
        if window is None or not hasattr(window, 'settings_store'): return
        from ..pdf_audit.cache import AuditCache
        from .deferred import submit
        def operation(cancelled):
            cache = AuditCache(window.settings_store.path.with_name('pdf-audit.sqlite'))
            try: cache.clear(); return cache.statistics()
            finally: cache.close()
        submit(dialog, 'audit_cache_clear', operation, lambda result: cache_result(dialog, result))
    clear.clicked.connect(empty)
    from .deferred import submit
    def statistics(cancelled):
        if window is None or not hasattr(window, 'settings_store'): return (0, 0)
        from ..pdf_audit.cache import AuditCache
        path = window.settings_store.path.with_name('pdf-audit.sqlite')
        if not path.exists(): return (0, 0)
        cache = AuditCache(path)
        try: return cache.statistics()
        finally: cache.close()
    submit(dialog, 'audit_cache_statistics', statistics, lambda result: cache_result(dialog, result),
        lambda text:dialog.audit_cache_status.setText(SettingsProcessingTexts.tr("The stock could not be checked. Check the diagnostics log.")))


def build(dialog):
    host = dialog._page_hosts['processing'].widget()
    layout = host.layout()
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(12)
    yield from build_recognition(dialog, layout)
    yield from build_placement(dialog, layout)
    yield from build_external(dialog, layout)
    build_saved_checks(dialog, layout)
    layout.addStretch()
    yield


def cache_result(dialog, result):
    count, size = result
    #: %1 counts the saved PDF checks, %2 is their size in MB.
    dialog.audit_cache_status.setText(SettingsProcessingTexts.tr("Saved PDF checks: %Ln file(s), %1", "", count).replace('%1', megabytes(size)))


def build_capacity(dialog, form, config):
    """Computing power: PC determined once, simultaneous pages, duration."""
    from ..ocr import capacity, timing

    dialog.ocr_system = list(capacity.specs())
    dialog.ocr_system_label = Hint()
    redetect = Button(SettingsProcessingTexts.tr("Determine again"))
    form.add_row(SettingsProcessingTexts.tr("This PC"), dialog.ocr_system_label, redetect)
    dialog.ocr_parallel = dialog.choice((), 0)
    dialog.ocr_parallel_help = Hint()
    form.add_row(SettingsProcessingTexts.tr("Simultaneous pages"), dialog.ocr_parallel, help_text=dialog.ocr_parallel_help)
    dialog.ocr_duration = Hint()
    form.add_row(SettingsProcessingTexts.tr("Expected duration"), dialog.ocr_duration)

    def fill(selected):
        cores, memory = dialog.ocr_system
        #: %n counts the processor cores, %1 is the memory in GB.
        dialog.ocr_system_label.setText(SettingsProcessingTexts.tr("%n core(s) · %1 GB memory", '', cores).replace('%1', number(memory / 1024)))
        combo = dialog.ocr_parallel
        combo.blockSignals(True)
        combo.clear()
        #: %1 is the recommended number of simultaneous pages.
        combo.addItem(SettingsProcessingTexts.tr("Automatic (recommended: %1)").replace('%1', number(capacity.recommended(cores, memory))), 0)
        for count in range(1, max(cores, selected, 1) + 1):
            combo.addItem(number(count), count)
        combo.setCurrentIndex(max(0, combo.findData(selected)))
        combo.blockSignals(False)
        explain()

    def explain():
        cores, memory = dialog.ocr_system
        workers = dialog.ocr_parallel.currentData() or capacity.recommended(cores, memory)
        # Keep the existing estimate rounding before applying regional notation.
        need = number(round(capacity.memory_needed_mb(workers) / 1024, 1), 1, trim=True)
        #: %n counts the simultaneous pages, %1 is the memory they need in GB.
        dialog.ocr_parallel_help.setText(SettingsProcessingTexts.tr("%n page(s) at a time, needs about %1 GB memory.", '', workers).replace('%1', need))
        seconds, measured = timing.per_page(route='ocr')
        total, _ = timing.estimate(100, workers, route='ocr')
        source = SettingsProcessingTexts.tr("measured on your last runs") if measured else SettingsProcessingTexts.tr("estimated, more precise after the first run")
        #: %1 is the seconds per page, %2 the duration of 100 pages (as in "about 2.1 h"), %3 how it was found.
        dialog.ocr_duration.setText(SettingsProcessingTexts.tr("about %1 s per page · 100 pages %2 (%3)").replace('%1', number(round(seconds / workers, 1), 1, trim=True))
                                    .replace('%2', timing.duration_text(total)).replace('%3', source))

    def again():
        dialog.ocr_system = list(capacity.specs(again=True))
        fill(dialog.ocr_parallel.currentData() or 0)
        if 'result_memory_mb' in dialog.__dict__:
            # Without an own choice "Memory for results" follows the new value.
            from .settings_search import refresh_memory
            refresh_memory(dialog, dialog.ocr_system[1])

    redetect.clicked.connect(again)
    dialog.ocr_parallel.currentIndexChanged.connect(lambda _index: explain())
    fill(config.ocr_parallel)
