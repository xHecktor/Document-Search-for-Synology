"""Build processing rows once, in their final sections, yielding between rows."""
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QFileDialog, QLabel
from .kit import Section, Form, Hint, Link, TextField, Button, CheckBox, Heading


def build(dialog):
    config = dialog.config
    host = dialog._page_hosts['processing'].widget()
    layout = host.layout()
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(12)
    text = Section('Texterkennung'); layout.addWidget(text)
    form = Form(); text.add(form)
    from ..ocr.engines import CHOICES
    dialog.ocr_engine = dialog.choice(CHOICES, config.ocr_engine)
    # Enough space for the complete engine name, also in stacked forms.
    dialog.ocr_engine.setMaximumWidth(16777215)
    auto_help = Hint()
    def show_engine_rule():
        auto_help.setText(
            'Scans und Neuaufbau: PaddleOCR nach bestandenem Selbsttest, sonst Tesseract. '
            'Textebene über unlesbarem Text: Tesseract.'
            if dialog.ocr_engine.currentData() == 'auto' else ''
        )
    dialog.ocr_engine.currentIndexChanged.connect(show_engine_rule)
    show_engine_rule()
    form.add_row('OCR-Engine', dialog.ocr_engine, help_text=auto_help)
    yield
    from .ocr_languages import OcrLanguages
    dialog.ocr_languages = OcrLanguages(config.ocr_languages, parent=form,engine=config.ocr_engine)
    dialog.ocr_languages.manage_requested.connect(dialog.manage_ocr_languages)
    form.add_row('OCR-Sprachen', dialog.ocr_languages)
    window = dialog.parentWidget()
    def languages():
        if window is not None and getattr(window, 'closing', False): return
        states = window.tool_updates.states if window is not None and hasattr(window, 'tool_updates') else {}
        dialog.ocr_languages.set_engine(dialog.ocr_engine.currentData(), states)
    dialog.ocr_engine.currentIndexChanged.connect(languages)
    if window is not None and hasattr(window, 'tool_updates'):
        from .lifetime import connect_for

        connect_for(dialog, window.tool_updates.changed, languages)  # Runde L2: nicht über das Fenster hinaus
        dialog.ocr_languages.proof_requested.connect(lambda code: window.tool_updates.language_selected(dialog.ocr_engine.currentData(), code))
    languages()
    yield
    dialog.ocr_default_mode = dialog.choice((('Markierte Seiten ergänzen', 'auto'), ('Vorhandene OCR neu erkennen', 'redo')), config.ocr_default_mode)
    dialog.ocr_mode_help = Hint()
    form.add_row('Voreinstellung für OCR-Aufträge', dialog.ocr_default_mode, help_text=dialog.ocr_mode_help)
    from ..ocr.options import mode_help
    def mode_changed():
        help_text = mode_help(dialog.ocr_default_mode.currentData())
        dialog.ocr_default_mode.setToolTip(help_text); dialog.ocr_mode_help.setText(help_text)
        dialog.refresh_ocr_options()
    dialog.ocr_default_mode.currentIndexChanged.connect(mode_changed)
    yield
    for name, caption, setting in (
        ('ocr_rotate_pages', 'Ausrichtung', 'Seitenausrichtung automatisch korrigieren'),
        ('ocr_deskew', 'Entzerren', 'Schräglage korrigieren'),
        ('ocr_pdfa', 'PDF/A', 'Ausgabe als PDF/A')):
        control = dialog.make_check(setting, getattr(config, name)); setattr(dialog, name, control)
        if name == 'ocr_pdfa':
            dialog.ocr_option_status = Hint()
            programs = Link('Programme und Updates'); programs.clicked.connect(lambda: dialog.tabs.set_page('programs'))
            form.add_row(caption, control, programs, help_text=dialog.ocr_option_status)
        else: form.add_row(caption, control)
        yield
    for name, caption, limits, suffix in (
        ('ocr_max_mb', 'Dateigröße höchstens', (1, 1024), ' MB'),
        ('ocr_timeout_seconds', 'Zeitlimit je Datei', (30, 3600), ' Sekunden')):
        control = dialog.number(getattr(config, name), *limits); control.setFixedWidth(120); control.setSuffix(suffix)
        setattr(dialog, name, control); form.add_row(caption, control)
        yield
    build_capacity(dialog, form, config)
    yield
    dialog.ocr_fallback = dialog.make_check('Bei Ausfall von PaddleOCR sichtbar auf Tesseract zurückfallen', config.ocr_fallback)
    form.add_row('', dialog.ocr_fallback)
    dialog.ocr_status = Hint()
    # hidden-adapter: Bestehende Programmprüfungen schreiben den OCR-Status; sichtbar sind die Statusbausteine der gewählten Programme.
    dialog.ocr_status.setParent(dialog); dialog.ocr_status.hide()
    dialog.ocr_engine.currentIndexChanged.connect(dialog.refresh_ocr_options)
    if window is not None and hasattr(window, 'tool_updates'): window.tool_updates.changed.connect(dialog.refresh_ocr_options)
    mode_changed()
    yield
    placement = Section('Ablage der OCR-Ergebnisse'); layout.addWidget(placement)
    placement.add(Hint('Gilt für „In dieser App“, ABBYY und andere Programme. Im OCR-Fenster lässt sich die Ablage je Auftrag ändern und auf diesen Standard zurücksetzen.'))
    from .ocr_placement import PlacementForm
    dialog.placement = PlacementForm(config, deferred=True)
    placement.add(dialog.placement)
    for _ in dialog.placement.build_steps(): yield
    dialog.placement.changed.connect(dialog.update_dirty)
    yield
    external = Section('Externe OCR'); layout.addWidget(external)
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
    other = Section('Andere Programme', flat=True); external.add(other)
    handoff = Form(); other.add(handoff)
    def folder_row(form, name, caption, placeholder=''):
        editor = TextField(getattr(config, name)); editor.setPlaceholderText(placeholder); setattr(dialog, name, editor)
        row = QWidget(); box = QHBoxLayout(row); box.setContentsMargins(0, 0, 0, 0); box.addWidget(editor, 1)
        choose = Button('Ordner wählen …'); box.addWidget(choose)
        choose.clicked.connect(lambda: editor.setText(QFileDialog.getExistingDirectory(dialog, caption, editor.text()) or editor.text()))
        form.add_row(caption, row)
    folder_row(handoff, 'external_ocr_directory', 'Übergabeordner', 'Dokumente/SDS-Externe-OCR')
    yield
    dialog.external_ocr_structure = dialog.choice((('Ordnerstruktur beibehalten', 'preserve'), ('Alle Dateien in einem Ordner', 'flat')), config.external_ocr_structure)
    handoff.add_row('Ordnerstruktur', dialog.external_ocr_structure)
    external.add(Heading('So erkennt die App fertige PDFs', level=2)); recognition = Form(); external.add(recognition)
    folder_row(recognition, 'external_ocr_result_directory', 'Rückgabeordner', 'Wie Übergabeordner')
    yield
    dialog.external_ocr_patterns = TextField(config.external_ocr_patterns)
    recognition.add_row('Ergebnisnamen', dialog.external_ocr_patterns, help_text='Mit Semikolon trennen; {name} steht für den Dateinamen ohne .pdf.')
    dialog.external_ocr_recursive = CheckBox('Unterordner der Rückgabe mit durchsuchen'); dialog.external_ocr_recursive.setChecked(config.external_ocr_recursive)
    external.add(dialog.external_ocr_recursive); external.add(Hint('Standard für neue Aufträge; in der PDF-Prüfung, Schritt 3, je Auftrag änderbar.'))
    yield
    cache_section = Section('Gespeicherte PDF-Prüfungen'); layout.addWidget(cache_section)
    cache_form = Form(); cache_section.add(cache_form)
    dialog.pdf_audit_cache_limit = dialog.number(config.pdf_audit_cache_limit, 100, 100000)
    cache_form.add_row('Höchstens Dateien', dialog.pdf_audit_cache_limit)
    dialog.audit_cache_status = Hint('Wird geprüft …')
    clear = Button('Leeren …'); cache_form.add_row('Bestand', dialog.audit_cache_status, clear)
    def empty():
        from .message_dialog import MessageBox
        if MessageBox.question(dialog, 'Gespeicherte PDF-Prüfungen löschen', 'Alle gespeicherten PDF-Prüfungen löschen?', MessageBox.StandardButton.Yes | MessageBox.StandardButton.No, MessageBox.StandardButton.No) != MessageBox.StandardButton.Yes: return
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
        lambda text:dialog.audit_cache_status.setText('Bestand konnte nicht geprüft werden. Diagnoseprotokoll prüfen.'))
    layout.addStretch()
    yield


def cache_result(dialog, result):
    from ..formatting import number, megabytes
    count, size = result
    dialog.audit_cache_status.setText('Gespeicherte PDF-Prüfungen: '+number(count)+' Dateien, '+megabytes(size))


def decimal(value):
    return f'{value:.1f}'.replace('.', ',').removesuffix(',0')


def build_capacity(dialog, form, config):
    """Rechenleistung: PC einmal ermittelt, gleichzeitige Seiten, Dauer (24.11.2026)."""
    from ..ocr import capacity, timing

    dialog.ocr_system = list(capacity.specs())
    dialog.ocr_system_label = Hint()
    redetect = Button('Neu ermitteln')
    form.add_row('Dieser PC', dialog.ocr_system_label, redetect)
    dialog.ocr_parallel = dialog.choice((), 0)
    dialog.ocr_parallel_help = Hint()
    form.add_row('Gleichzeitige Seiten', dialog.ocr_parallel, help_text=dialog.ocr_parallel_help)
    dialog.ocr_duration = Hint()
    form.add_row('Voraussichtliche Dauer', dialog.ocr_duration)

    def fill(selected):
        cores, memory = dialog.ocr_system
        dialog.ocr_system_label.setText(f'{cores} {"Kern" if cores == 1 else "Kerne"} · '
                                        f'{round(memory / 1024)} GB Arbeitsspeicher')
        combo = dialog.ocr_parallel
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(f'Automatisch (empfohlen: {capacity.recommended(cores, memory)})', 0)
        for count in range(1, max(cores, selected, 1) + 1):
            combo.addItem(str(count), count)
        combo.setCurrentIndex(max(0, combo.findData(selected)))
        combo.blockSignals(False)
        explain()

    def explain():
        cores, memory = dialog.ocr_system
        workers = dialog.ocr_parallel.currentData() or capacity.recommended(cores, memory)
        need = decimal(capacity.memory_needed_mb(workers) / 1024)
        pages = 'Seite' if workers == 1 else 'Seiten'
        dialog.ocr_parallel_help.setText(f'{workers} {pages} gleichzeitig, braucht etwa {need} GB Arbeitsspeicher.')
        seconds, measured = timing.per_page(route='ocr')
        total, _ = timing.estimate(100, workers, route='ocr')
        source = 'gemessen an deinen letzten Läufen' if measured else 'geschätzt, genauer nach dem ersten Lauf'
        dialog.ocr_duration.setText(f'etwa {decimal(seconds / workers)} s je Seite · 100 Seiten '
                                    f'{timing.duration_text(total)} ({source})')

    def again():
        dialog.ocr_system = list(capacity.specs(again=True))
        fill(dialog.ocr_parallel.currentData() or 0)
        if 'result_memory_mb' in dialog.__dict__:
            # Abnahme L, Punkt 6: ohne eigene Wahl folgt „Speicher für Treffer“ dem neuen Wert.
            from .settings_search import refresh_memory
            refresh_memory(dialog, dialog.ocr_system[1])

    redetect.clicked.connect(again)
    dialog.ocr_parallel.currentIndexChanged.connect(lambda _index: explain())
    fill(config.ocr_parallel)
