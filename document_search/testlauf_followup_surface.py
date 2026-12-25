"""Read-only acceptance checks for PDF audit, search and storage."""
from .testlauf_wait import wait_ms  # instead of QTest.qWait
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QSettings, Qt
from PySide6.QtGui import QPainter, QPdfWriter, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid

from .testlauf_report import SECTION_NAMES
from .ui.latency import testlauf_work


class PdfFrames(QObject):
    def __init__(self, dialog):
        super().__init__()
        self.opening = None
        self.dialog = dialog
        self.ocr_y = None
        self.switching = False

    def eventFilter(self, widget, event):
        if (event.type() == QEvent.Type.UpdateRequest and widget is self.dialog
                and self.opening is None and hasattr(self, 'missing')):
            self.finish_opening()
        if event.type() != QEvent.Type.Paint or not isinstance(widget, QWidget):
            return False
        if self.opening is None:
            self.opening_paint(widget, event)
        if self.switching and self.ocr_y is None and widget is self.dialog.workspace_scroll.viewport():
            self.ocr_y = self.heading_y()
        return False

    def opening_paint(self, widget, event):
        from .ui.pdf_audit_dialog import PdfAuditDialog
        if not hasattr(self, 'missing'):
            if widget is not self.dialog:
                return
            if not widget.__dict__.get('_build_complete'):
                self.opening = 100
                return
            self.first_frame_pixels = max(1, widget.width() * widget.height())
            self.missing = QRegion(widget.rect())
            # The native frame sends individual paint events to opaque
            # children, such as the menu bar.
        if widget is self.dialog or self.dialog.isAncestorOf(widget):
            offset = QPoint() if widget is self.dialog else widget.mapTo(self.dialog, QPoint())
            self.missing = self.missing.subtracted(event.region().translated(offset))

    def finish_opening(self):
        pixels = sum(rect.width() * rect.height() for rect in self.missing)
        self.opening = round(100 * pixels / self.first_frame_pixels, 2)

    def heading_y(self):
        return self.dialog.sections[2].toggle.mapTo(self.dialog, QPoint()).y()


class FollowupSurfaceSteps:
    def followup_surface_step(self, step):
        area = step['bereich']
        if area == 'pdf_pruefung':
            self.audit_surface(step)
        elif area == 'speicherpruefungen':
            self.storage_open_surface()
        elif area == 'suchkopf':
            self.search_header_surface(step)
        elif area == 'papierkorb':
            self.recycle_surface()
        elif area == 'speicherprotokoll':
            self.route_log_surface()
        else:
            return False
        return True

    def audit_surface(self, step):
        from .ui.pdf_audit_preview import AuditPreview
        layout_file = self.directory / f'{self.report.step_number:02d}-pdf-pruefung-layout.ini'
        layout = QSettings(str(layout_file), QSettings.Format.IniFormat)
        layout.clear()
        layout.setValue(AuditPreview.VISIBLE_KEY, step.get('vorschau', True))
        previous = getattr(self, '_audit_layout_handoff', None)
        self._audit_layout_handoff = None
        if previous and not step.get('vorschau', True):
            for key, value in previous.items():
                layout.setValue(key, value)
            self.extra['vorgaenger_layout'] = sorted(previous)
        layout.setValue('pdf_preview_splitter', [120, 740])
        dialog = self.window.prepare_pdf_audit(layout_settings=layout)
        self.surface_dialogs.add(dialog)
        dialog.finished.connect(lambda _: self.surface_dialogs.discard(dialog))
        dialog.finished.connect(dialog.deleteLater)
        started = time.monotonic()

        def prebuilt():
            self.extra['vorbau_ms'] = round((time.monotonic() - started) * 1000, 2)
            if not dialog._build_complete:
                return False
            self.inspect_prepared_audit(dialog, layout, step)
            return True

        self.wait_for(prebuilt, 30)

    def inspect_prepared_audit(self, dialog, layout, step):
        from .ui.pdf_audit_preview import AuditPreview
        from .testlauf_geometry import assert_opening, opening_data
        frames = PdfFrames(dialog)
        targets = [dialog, *dialog.findChildren(QWidget)]
        for widget in targets:
            widget.installEventFilter(frames)
        try:
            self.window.show_pdf_audit(dialog, time.perf_counter())
            deadline = time.monotonic() + 2
            while frames.opening is None and not hasattr(frames, 'missing') and time.monotonic() < deadline:
                wait_ms(20)
            if frames.opening is None and hasattr(frames, 'missing'):
                frames.finish_opening()
            self.extra['ungezeichnet'] = frames.opening
            opening = opening_data(dialog, step)
            if opening is None or frames.opening is None:
                raise AssertionError('No first picture of the PDF check was measured.')
            self.extra.update(opening)
            assert_opening(opening, 'pdf_pruefung', step)
            if frames.opening:
                raise AssertionError('The PDF check was incomplete in the first picture.')
            expected_preview = step.get('vorschau', True)
            preview = dialog.page_preview
            toolbar_enabled = preview.preview.tools.groups_menu.menuAction().isEnabled()
            from .testlauf_sichtung import check_view_menu
            self.extra['menue_ansicht'] = check_view_menu(dialog.view_menu, audit=True)
            self.extra.update(werkzeugleiste_menue=toolbar_enabled,
                              vorschau_erstes_bild=preview.preview.isVisible())
            if toolbar_enabled != expected_preview or preview.preview.isVisible() != expected_preview:
                raise AssertionError('Preview and toolbar menu do not match the setting when the dialog opens.')
            if not expected_preview:
                dialog.preview_action.trigger()
            dialog.resize(900, dialog.height())
            dialog.sections[1].set_expanded(True)
            dialog.sections[2].set_expanded(True)
            dialog.table.clearSelection()
            wait_ms(50)
            before = self.audit_columns_data(dialog)
            self.extra.update(before)
            self.check_audit_columns(before)
            if step.get('markierungskopf'):
                from .testlauf_sichtung import check_mark_header, mark_header_data
                self.extra['markierungskopf'] = mark_header_data(dialog.table.horizontalHeader())
                check_mark_header(self.extra['markierungskopf'])
            self.extra['schmale_teilung_verworfen'] = not layout.contains(dialog.result_splitter.key)
            if not self.extra['schmale_teilung_verworfen']:
                raise AssertionError('The saved split was taken over although it is too narrow.')
            if not expected_preview:
                preview.detach_preview()
                if preview.detached is None:
                    raise AssertionError('The preview could not be detached.')
                dialog.preview_action.trigger()
                wait_ms(30)
                hidden = self.audit_columns_data(dialog)
                self.extra['teilung_vorher'] = before
                self.extra['teilung_ausgeblendet'] = hidden
                if (preview.detached is not None or hidden['vorschau_sichtbar']
                        or not preview.pages.isVisible() or hidden['liste_breite'] <= before['liste_breite']):
                    raise AssertionError('Hiding must release the preview area for results and pages.')
                if layout.value(AuditPreview.VISIBLE_KEY, True, type=bool):
                    raise AssertionError('The hidden preview was not saved.')
                dialog.preview_action.trigger()
                wait_ms(30)
                restored = self.audit_columns_data(dialog)
                self.extra['wiederhergestellt'] = restored
                self.check_audit_columns(restored)
                widths = ('liste_breite', 'seitenliste_breite', 'vorschau_breite')
                scale = dialog.devicePixelRatioF()
                differences = {key: round((restored[key] - before[key]) * scale, 2) for key in widths}
                self.extra.update(teilung_delta_bildschirmpixel=differences, skalierung=scale)
                if (any(abs(delta) > 1 for delta in differences.values())
                        or not layout.value(AuditPreview.VISIBLE_KEY, False, type=bool)):
                    raise AssertionError('The previous split of the preview was not restored.')
                return

            filename = self.directory / 'pdf-pruefung-beispiel.pdf'
            with testlauf_work():
                if step.get('unlesbarer_text'):
                    from .testlauf_pdf_fixtures import add_invoice_attachment, unreadable_pdf
                    add_invoice_attachment(unreadable_pdf(filename))
                else:
                    writer = QPdfWriter(str(filename))
                    painter = QPainter(writer)
                    painter.drawText(QPoint(300, 300), 'PDF-Prüfung')
                    painter.end()
                    del writer
            deadline = time.monotonic() + 5
            while dialog.worker and time.monotonic() < deadline:
                wait_ms(20)
            if dialog.worker:
                raise AssertionError('The saved PDF check is still loading.')
            started = time.monotonic()
            if not dialog.accept_files((str(filename),)):
                raise AssertionError('The PDF check did not take over the selected sample file.')
            self.extra['pdf_uebernahme_ms'] = round((time.monotonic() - started) * 1000, 2)
            deadline = started + 5
            while (dialog.worker or not preview.pages.count()) and time.monotonic() < deadline:
                wait_ms(20)
            selected = dialog.selected()
            self.extra['pdf_uebernahme'] = dict(
                ausgewaehlt=selected is not None and selected.path == str(filename),
                markiert=str(filename) in dialog.model.marks,
                vorschauseiten=preview.pages.count(),
            )
            if (dialog.worker or self.extra['pdf_uebernahme_ms'] >= 1000
                    or preview.path != str(filename)
                    or self.extra['pdf_uebernahme'] != dict(ausgewaehlt=True, markiert=True, vorschauseiten=1)):
                raise AssertionError('Taking over a file must quickly select, mark and show the sample file.')
            if step.get('unlesbarer_text'):
                dialog.filters.choose('status', 'unreadable')
                self.extra['lesbarkeit'] = dict(ergebnis=selected.status,
                                                seiten_fuer_ocr=len(dialog.model.pages_for(selected)),
                                                sichtbare_pdfs=dialog.proxy.rowCount(),
                                                seitenzustand=preview.pages.source.state(0))
                if self.extra['lesbarkeit'] != dict(ergebnis='unreadable', seiten_fuer_ocr=1,
                                                     sichtbare_pdfs=1, seitenzustand='unreadable'):
                    raise AssertionError('The unreadable page is missing in the result, in the filter or in the page'
                                         ' list.')
            from .testlauf_sichtung import compare_preview_heads, preview_head
            audit_head = preview_head(preview.preview)
            main_head = getattr(self, '_main_preview_head', None)
            self.extra['vorschau_kopf'] = dict(pdf_pruefung=audit_head, hauptfenster=main_head)
            if main_head is not None:
                compare_preview_heads(main_head, audit_head)
            selected = self.audit_columns_data(dialog)
            self.extra['mit_datei'] = selected
            self.check_audit_columns(selected)
            switches = []
            for route in ('external', 'internal'):
                dialog.workspace_scroll.ensureWidgetVisible(dialog.sections[2].toggle)
                frames.ocr_y = None
                frames.switching = True
                dialog.ocr_route.setCurrentIndex(dialog.ocr_route.findData(route))
                wait_ms(1000)
                frames.switching = False
                settled = frames.heading_y()
                shift = abs(settled - frames.ocr_y) if frames.ocr_y is not None else None
                switches.append(dict(weg=route, erstes_bild=frames.ocr_y, nach_1_s=settled, verschiebung=shift))
            self.extra['ocr_wechsel'] = switches
            if any(item['verschiebung'] is None for item in switches):
                raise AssertionError('No first picture was measured when changing the OCR way.')
            self.extra['verschiebung'] = max(item['verschiebung'] for item in switches)
            if self.extra['verschiebung'] > 2:
                raise AssertionError('The OCR header moves by more than 2 px.')
            if step.get('ablageformular'):
                from .testlauf_sichtung import check_placement_form, placement_form_data
                self.extra['ablageformular'] = dict(intern=placement_form_data(dialog.placement),
                                                    extern=placement_form_data(dialog.exchange.placement))
                for values in self.extra['ablageformular'].values():
                    check_placement_form(values)
            if step.get('unlesbarer_text'):
                self.audit_ocr_example(dialog, filename)
            self.extra['bild'] = self.surface_picture(dialog, 'pdf_pruefung')
            if step.get('unlesbarer_text'):
                self.audit_graphics_examples(dialog)
                self.audit_special_examples(dialog, filename)
                self.audit_comparison_examples(dialog)
                if step.get('ablageformular'):
                    dialog.set_result_height(dialog.sections[1].height() + 24)
                    layout.setValue('audit-preview/pdf-display', 2)
                    self._audit_layout_handoff = {
                        key: layout.value(key) for key in layout.allKeys()
                        if key in {'audit-preview/pdf-display', 'audit/result-height'}
                        or 'result-height-handle' in key
                    }
        finally:
            for widget in targets:
                if isValid(widget):
                    widget.removeEventFilter(frames)
            dialog.reject()

    def audit_ocr_example(self, dialog, filename):
        from dataclasses import replace

        from .ocr.discovery import probe
        from .ui.deferred import submit

        config = replace(dialog.config, ocr_engine='tesseract', ocr_languages='eng',
                         ocr_pdfa=False, ocr_rotate_pages=False, ocr_deskew=False,
                         ocr_placement='adjacent', ocr_name_suffix='_OCR')
        ready = []
        submit(dialog, 'testlauf_ocr_probe', lambda cancelled: probe(config, cancelled),
               ready.append, lambda _: ready.append(None))
        deadline = time.monotonic() + 35
        while not ready and time.monotonic() < deadline:
            wait_ms(30)
        if not ready:
            raise AssertionError('The check of Tesseract exceeded the time limit of the test run.')
        tools = ready[0]
        if not tools or not tools.ready or not tools.textonly_pdf:
            self.extra['ocr_beispiel'] = dict(uebersprungen=True, grund='Tesseract mit textonly_pdf und Englisch fehlt.')
            return
        dialog.sections[1].set_expanded(False)
        job = dict(allow_smb=False, mode='auto', replace_source=False, skipped=0, roots=[],
                   unreadable_action='overlay')
        dialog.auditOcr.start_worker(config, (str(filename),), job, {}, None)
        preview = dialog.page_preview
        run = dialog.run_results
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            output = getattr(run.selected(), 'output', '')
            if output and output == preview.path and preview.pages.count() and preview.viewer.display_mode == 1:
                if not dialog.worker and preview.viewer.text_ready():
                    break
                preview.viewer.request_position_text(0)
            wait_ms(30)
        result = run.selected()
        viewer = preview.viewer
        words = ' '.join(word.text for word in viewer.position_words.get(0, ()))
        from .pdf_audit.special import attachment_manifest
        attachments = bool(result and result.output and attachment_manifest(result.output) == attachment_manifest(filename))
        values = dict(reiter=run.tabs.currentIndex(), abschnitt_offen=dialog.sections[1].expanded,
                      ergebnis=run.table.item(0, 1).text() if run.table.rowCount() else '',
                      vorschau_ergebnis=bool(result and result.output == preview.path),
                      textmodus=viewer.display_mode == 1, hinweis=0 in viewer.hidden_text_pages,
                      lesbar='SYNTHETIC DOCUMENT TEST' in words, anhaenge_erhalten=attachments)
        self.extra['ocr_beispiel'] = values
        if (values['reiter'] != 1 or not values['ergebnis'].startswith('Unlesbaren Text überlagert')
                or not all(values[key] for key in ('abschnitt_offen', 'vorschau_ergebnis', 'textmodus', 'hinweis', 'lesbar', 'anhaenge_erhalten'))):
            raise AssertionError('The OCR result preview must show the recognized text layer without control'
                                 ' characters.')

    def audit_graphics_examples(self, dialog):
        from .testlauf_pdf_fixtures import graphics_examples
        from .ui.pdf_audit_pages import PageModel

        inline, graphic, header = (self.directory / name for name in ('inline.pdf', 'grafik.pdf', 'scan-kopfzeile.pdf'))
        graphics_examples(inline, graphic, header)
        dialog.accept_files(tuple(map(str, (inline, graphic, header))))
        deadline = time.monotonic() + 10
        while dialog.worker and time.monotonic() < deadline:
            wait_ms(30)
        page_list = PageModel(dialog)
        measured = {}
        captions = {}
        for result in dialog.model.rows:
            page_list.load(result, result.pages)
            # Page state keys are compared; the caption stays in the report only.
            measured[Path(result.path).name] = dict(zustand=page_list.state(0),
                                                    fuer_ocr=len(dialog.model.pages_for(result)))
            captions[Path(result.path).name] = page_list.status(0)[1]
        self.extra['pdf_sonderseiten'] = measured
        self.extra['pdf_sonderseiten_texte'] = captions
        expected = {
            inline.name: dict(zustand='no_text', fuer_ocr=1),
            graphic.name: dict(zustand='graphics', fuer_ocr=0),
            header.name: dict(zustand='scant_scan', fuer_ocr=1),
        }
        if measured != expected:
            raise AssertionError('A scan with a header line, an embedded image and a graphics page were not told'
                                 ' apart.')

    def audit_special_examples(self, dialog, invoice):
        from .testlauf_pdf_fixtures import special_examples
        from .ui.pdf_audit_marks import NOTE_COLUMN, STATUS_COLUMN
        from .ui.kit import CHIPS_ROLE

        form, xfa, portfolio = (self.directory / name for name in ('acroform.pdf', 'xfa.pdf', 'pdf-mappe.pdf'))
        special_examples(form, xfa, portfolio)
        dialog.accept_files(tuple(map(str, (invoice, form, xfa, portfolio))))
        deadline = time.monotonic() + 10
        while dialog.worker and time.monotonic() < deadline:
            wait_ms(30)
        from .pdf_audit.special import hint_keys
        models = {}
        for row, result in enumerate(dialog.model.rows):
            # States and keys are compared; the displayed texts stay in the report only.
            models[Path(result.path).name] = dict(
                ergebnis=dialog.model.index(row, STATUS_COLUMN).data(),
                hinweise=dialog.model.index(row, NOTE_COLUMN).data(CHIPS_ROLE),
                zustand=result.status, grund=result.reason, hinweis_kennungen=hint_keys(result),
                markiert=result.path in dialog.model.marks,
            )
        dialog.filters.choose('hints', 'with')
        visible = {Path(result.path).name for row in range(dialog.proxy.rowCount())
                   if (result := dialog.proxy.index(row, 0).data(Qt.ItemDataRole.UserRole))}
        self.extra['pdf_sonderfaelle'] = dict(dateien=models, mit_hinweisen=sorted(visible))
        if (set(models) != {invoice.name, form.name, xfa.name, portfolio.name}
                or visible != {invoice.name, form.name}
                or models[invoice.name]['hinweis_kennungen'] != ('attachments',)
                or models[form.name]['hinweis_kennungen'] != ('forms',)
                or len(models[invoice.name]['hinweise']) != 1 or len(models[form.name]['hinweise']) != 1
                or models[xfa.name]['markiert'] or models[xfa.name]['grund'] != 'xfa'
                or models[portfolio.name]['markiert'] or models[portfolio.name]['grund'] != 'collection'):
            raise AssertionError('Hints, filters or special PDF cases that cannot be checked are wrong.')

    def audit_comparison_examples(self, dialog):
        from dataclasses import replace
        from .ocr.discovery import find_tool
        from .testlauf_pdf_fixtures import mismatched_pdf, partial_image_text_pdf, unreadable_pdf
        from .ui.kit import SplitButton

        if not isinstance(dialog.start, SplitButton):
            raise AssertionError('The PDF check needs the split check button.')
        choices = [action.text() for action in dialog.start.menu().actions()]
        question = dialog.auditScan.thorough_decision()
        estimate = question.text.text()
        question.deleteLater()
        from .ui.pdf_audit_build import AuditBuildTexts
        # Compared with the translated menu entry; the estimate must name a duration.
        if (AuditBuildTexts.tr("Check thoroughly (slower)") not in choices
                or not any(character.isdigit() for character in estimate)):
            raise AssertionError('The thorough check or the estimate is missing.')
        self.extra['gruendliche_pruefung'] = dict(wege=choices, schaetzung=estimate)

        config = dialog.config
        dialog.config = replace(config, ocr_languages='eng')
        try:
            dialog.filters.choose('hints', 'all')
            wrong = mismatched_pdf(self.directory / 'abweichender-text.pdf')
            extra = partial_image_text_pdf(self.directory / 'text-im-bild.pdf')
            dialog.accept_files(tuple(map(str, (wrong, extra))))
            deadline = time.monotonic() + 30
            while dialog.worker and time.monotonic() < deadline:
                wait_ms(30)
            if dialog.worker or len(dialog.model.rows) != 2:
                raise AssertionError('The synthetic text comparison was not completed.')
            wrong_result, extra_result = dialog.model.rows
            measured = dict(abweichung=wrong_result.status, zusaetzlicher_bildtext=bool(extra_result.image_text),
                            seiten_fuer_ocr=len(dialog.model.pages_for(wrong_result)),
                            nur_hinweis=len(dialog.model.pages_for(extra_result)) == 0)
            self.extra['textabgleich'] = measured
            if wrong_result.comparison_note in ('tesseract_missing', 'languages_missing'):
                measured.update(uebersprungen=True, grund=wrong_result.comparison_note)
                return
            if (wrong_result.status != 'mismatch' or measured['seiten_fuer_ocr'] != 1
                    or not measured['zusaetzlicher_bildtext'] or not measured['nur_hinweis']):
                raise AssertionError('A wrong text layer and additional text in images were not told apart.')

            folder = self.directory / 'gruendliche-pruefung'
            folder.mkdir(exist_ok=True)
            unreadable_pdf(folder / 'durchsuchbar.pdf', keep_unicode=True)
            dialog.roots.clear()
            dialog.roots.addItem(str(folder))
            stages = []
            dialog.begin(thorough=True)
            worker = dialog.worker
            if worker is None:
                raise AssertionError('The thorough check was not started.')

            def cancel(status):
                stages.append(getattr(status, 'key', status))
                if getattr(status, 'key', None) == 'compare_progress':
                    dialog.pause()

            worker.stage.connect(cancel)
            event = worker.cancelled
            deadline = time.monotonic() + 20
            while dialog.worker and time.monotonic() < deadline:
                wait_ms(30)
            self.extra['gruendliche_pruefung']['abgebrochen'] = event.is_set() and dialog.worker is None
            if not stages or not self.extra['gruendliche_pruefung']['abgebrochen']:
                raise AssertionError('The thorough comparison reports no progress or cannot be canceled.')
        finally:
            dialog.config = config

    @staticmethod
    def audit_columns_data(dialog):
        from .ui.pdf_audit_marks import MARK_COLUMN, FILE_COLUMN, FOLDER_COLUMN
        preview = dialog.page_preview
        table = dialog.table
        header = table.horizontalHeader()
        columns = (MARK_COLUMN, FILE_COLUMN, FOLDER_COLUMN)
        visible = preview.preview.isVisible()
        def top(widget):
            return widget.mapTo(dialog, QPoint()).y()
        edges = {}
        overflow = 0
        if visible:
            pane = preview.preview
            content = pane.toolbar if pane.toolbar.isVisible() else pane.tabs if pane.tabs.isVisible() else pane.splitter
            edges = dict(kopf=[top(header), top(preview.pages.horizontalHeader()), top(pane.pane_header)],
                         inhalt=[top(table.viewport()), top(preview.pages.viewport()), top(content)])
            viewport = dialog.workspace_scroll.viewport()
            right = max((widget.mapTo(viewport, QPoint()).x() + widget.width()
                         for widget in (pane.pane_header, pane.notice, pane.message) if widget.isVisible()), default=0)
            overflow = max(0, right - viewport.width())
        viewport = dialog.workspace_scroll.viewport()
        return dict(vorschau_sichtbar=visible, liste_breite=table.width(),
                    arbeitsbreite=viewport.width(), trennbreiten=dialog.result_splitter.sizes(),
                    seitenliste_breite=preview.pages.width(), vorschau_breite=preview.preview.width() if visible else 0,
                    vorschau_ueberstand_px=overflow,
                    listen_spalten_sichtbar=all(not table.isColumnHidden(c)
                        and header.sectionViewportPosition(c) >= 0
                        and header.sectionViewportPosition(c) + header.sectionSize(c) <= header.viewport().width()
                        for c in columns), oberkanten=edges)

    @staticmethod
    def check_audit_columns(values):
        if not values['listen_spalten_sichtbar'] or not values['vorschau_sichtbar']:
            raise AssertionError('Marking, file, folder and preview must be visible.')
        if values['vorschau_ueberstand_px']:
            raise AssertionError('The PDF preview extends beyond the visible area on the right.')
        if any(max(row) - min(row) > 2 for row in values['oberkanten'].values()):
            raise AssertionError('Headers and contents of the three PDF areas are not aligned.')

    def storage_open_surface(self):
        w = self.window
        settings = None
        previous_tasks = set()
        counts = []
        inventory_counts = []
        self.extra.update(speicherpruefungen=counts, speicherinventuren=inventory_counts)

        def ready():
            nonlocal settings, previous_tasks
            if any(job.kind.startswith('storage_') for job in w.jobs.values()):
                return False
            if settings is None:
                previous_tasks = set(self._task_kinds)
                # Earlier plan steps can leave a fresh inventory. Make the next
                # automatic read due without discarding its saved share list.
                w.storage.inventory.checked = None
                settings = w.prepare_settings('storage')
                self.surface_dialogs.add(settings)
                settings.show()
                return False
            if settings._storage_check_pending:
                return False
            new_tasks = [kind for identifier, kind in self._task_kinds.items()
                         if identifier not in previous_tasks]
            counts.append(sum(kind in ('storage_probe', 'storage_inventory') for kind in new_tasks))
            inventory_counts.append(new_tasks.count('storage_inventory'))
            if len(counts) < 3:
                settings.tabs.set_page('connection')
                settings.tabs.set_page('storage')
                return False
            settings.reject()
            w.finish_settings(settings, settings.result())
            self.surface_dialogs.discard(settings)
            if inventory_counts != [1, 1, 1] or len(set(counts)) != 1:
                raise AssertionError(
                    'Opening the storage locations must start an inventory. Changing the page must not start another'
                    ' check within five minutes.'
                )
            return True

        self.wait_for(ready, 30)

    def search_header_surface(self, step):
        w = self.window
        def ready():
            if w.search_bar.timer.isActive() or not self.idle():
                return False
            # The line "Searching for:" changes its height when it is shown; update the layout first.
            from PySide6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, int(QEvent.Type.LayoutRequest))
            line = w.search_bar.interpretation
            buttons = [button for button in (w.refine_button, w.all_filters_button) if button.isVisible()]
            height = w.search_area.height()
            offset = max(abs(button.mapTo(w,QPoint()).y() - line.mapTo(w,QPoint()).y()) for button in buttons)
            right = all(button.mapTo(w,button.rect().topRight()).x() < line.mapTo(w,QPoint()).x() for button in buttons)
            # The line itself reads rows and shortening (kit.WordLine, at most two rows).
            step_height = max(1, line.minimumSizeHint().height())
            line_count = min(2, -(-line.heightForWidth(max(line.width(), 1)) // step_height))
            self.extra.update(suchkopf_hoehe=height, satz_zeilen=line_count,
                              oberkanten_abstand=offset, satz_rechts=right, gekuerzt=bool(line.toolTip()))
            # Line "Searching for:"; words are never shortened, at most two rows, otherwise the whole sentence is in
            # the tooltip.
            needed = 3 if line.elided() else line_count
            self.extra.update(satz_breite=line.contentsRect().width(), satz_zeilen_ungekuerzt=needed,
                              woerter=[link.text_value() for link in line.links()] if hasattr(line, 'links') else [])
            # The line of search words belongs to the search area; the bottom edge counts up to the last visible
            # row.
            notice = getattr(w.search_bar, 'spelling_notice', None)
            words = bool(notice is not None and notice.isVisible() and w.search_area.isAncestorOf(notice))
            rows = [*buttons, line, *((notice,) if words else ())]
            bottom = height - max(button.mapTo(w.search_area, QPoint()).y() + button.height()
                                  for button in rows)
            self.extra['suchwoerter_zeile'] = words
            top = w.search_input.mapTo(w.search_area, QPoint()).y()
            self.extra.update(abstand_oben=top, abstand_unten=bottom)
            if abs(top - 16) > 2 or abs(top - bottom) > 2:
                raise AssertionError('The search area needs the same margin of 16 px above and below.')
            if line_count <= 1:
                heights = self.__dict__.setdefault('_search_header_heights', {})
                previous = heights.setdefault(words, height)
                if height != previous or abs(bottom - 16) > 2:
                    raise AssertionError('An empty search header and one with a single line need the same space and a'
                                         ' margin of 16 px.')
            if offset > 2 or not right or line_count > 2:
                raise AssertionError('The alignment or the number of lines of the search header differs.')
            if needed > 2 and not line.toolTip():
                raise AssertionError('The line “Searching for:” needs more than two lines, but without a tooltip.')
            if step.get('gekuerzt') and (line_count != 2 or not line.toolTip()):
                raise AssertionError('The long search needs two lines and the full sentence in the tooltip.')
            return True
        self.wait_for(ready, 30)

    def recycle_surface(self):
        w = self.window
        def ready():
            if not self.idle():
                return False
            proxy, model, panel = w.proxy, w.model, w.filters
            from .search.facets import counts
            from .search.result_filters import is_recycle
            rows = [row for row in model.rows if proxy.nas_predicate is None or proxy.nas_predicate(row[0])]
            expected = counts(rows, proxy.filters)['recycle']
            if not hasattr(self, '_recycle_fixture'):
                self._recycle_fixture = not expected
            if self._recycle_fixture:
                proxy, model, panel, expected = self.recycle_fixture()
            recycle = int(panel.recycle_count.text())
            if recycle != expected:
                raise AssertionError('The recycle bin counter differs from the filtered results.')
            tooltip = panel.include_recycle.toolTip()
            hidden = proxy.filters.exclude_recycle
            headers = [proxy.entries[row] for row in proxy.header_positions]
            self.extra.update(papierkorb_zaehler=recycle, papierkorb_tooltip=tooltip,
                              abschnittskoepfe=[SECTION_NAMES.get(key, key) for key in headers],
                              synthetische_treffer=self._recycle_fixture)
            self.extra['abschnitte'] = {SECTION_NAMES.get(key, key): proxy.filtered_counts.get(key, 0)
                                        for key in proxy.section_titles}
            from .ui.result_filter_panel import ResultFilterTexts
            source = (ResultFilterTexts.tr('%Ln result(s) from the recycle bin hidden', '', recycle) if hidden
                      else ResultFilterTexts.tr('%Ln result(s) from the recycle bin shown', '', recycle))
            if not recycle or tooltip != source or panel.include_recycle.isChecked() == hidden:
                raise AssertionError('Results from the recycle bin and a matching tooltip are needed.')
            previous = getattr(self, '_recycle_count', recycle)
            self._recycle_count = recycle
            if previous != recycle:
                raise AssertionError('The recycle bin counter changes when showing or hiding.')
            if not proxy.sections:
                if headers:
                    raise AssertionError('The flat list contains section headers.')
            else:
                section = None
                for entry in proxy.entries:
                    if isinstance(entry, str):
                        section = entry
                    elif is_recycle(model.rows[entry][0]) != (section == 'recycle_bin'):
                        raise AssertionError('Results from the recycle bin were assigned to a wrong section.')
                if ('recycle_bin' in headers) != (not hidden) or proxy.filtered_counts.get('recycle_bin', 0) != (0 if hidden else recycle):
                    raise AssertionError('The visible recycle bin section does not match the counter.')
            return True
        self.wait_for(ready, 30)

    def recycle_fixture(self):
        from .search.facets import counts
        from .search.models import SearchHit
        from .ui.result_filter_panel import ResultFilterPanel
        from .ui.results_model import ResultsModel, ResultsProxy
        model = ResultsModel()
        proxy = ResultsProxy(model)
        proxy.setSourceModel(model)
        panel = ResultFilterPanel(None)
        rows = [
            (SearchHit('Beispiel.txt', '/Beispiele/Beispiel.txt', '', False), None),
            (SearchHit('Beispiel.txt', '/Beispiele/#recycle/Beispiel.txt', '', False), None),
        ]
        model.append_rows(rows)
        panel.include_recycle.setChecked(not self.window.proxy.filters.exclude_recycle)
        filters = panel.values()
        proxy.set_filters(filters)
        proxy.set_sections(self.window.proxy.sections)
        panel.set_facets(counts(rows, filters))
        return proxy, model, panel, 1

    def route_log_surface(self):
        from .search.route_diagnostics import DETAIL_LIMIT, PROBLEM_STATES
        with self.report.lock:
            details = dict(self.route_details)
            summaries = self.route_summaries
            maximum = self.route_max_details
        self.extra.update(speicherweg_zusammenfassungen=summaries, speicherweg_details_max=maximum,
                          speicherweg_abweichungen=[dict(zustand=state, grund=reason, anzahl=count)
                                                   for (state, reason), count in details.items()])
        if not summaries or maximum > DETAIL_LIMIT or any(
                state not in PROBLEM_STATES for state, _ in details):
            raise AssertionError('Summaries of the storage ways or the limit for differences are missing.')
