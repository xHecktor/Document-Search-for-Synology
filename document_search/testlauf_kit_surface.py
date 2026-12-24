"""App-wide inspection through existing dialog and settings entry points."""
from .ui.latency import testlauf_work, window_for
import time
from .testlauf_storage_surface import StorageSurfaceSteps
from .testlauf_followup_surface import FollowupSurfaceSteps
from .testlauf_widgets import control_data,editor_data


class KitSurfaceSteps(FollowupSurfaceSteps, StorageSurfaceSteps):
    @testlauf_work()
    def surface_picture(self,widget,area,suffix=''):
        from .testlauf_window_metrics import window_metrics, assert_window_metrics
        values = window_metrics(window_for(widget), self.window, *self.surface_dialogs)
        self.extra.update(values)
        assert_window_metrics(window_for(widget), values)
        self.extra.update(control_data(widget))
        return super().surface_picture(widget,area,suffix)

    def inspect_dialog(self,dialog,area,*,started=None,settings=None,focus=None,step=None):
        self.surface_dialogs.add(dialog)
        step=step or {}
        probes_before_open = self.diagnostic_counts['powershell_probe']
        click={}
        def ready():
            if self.window.jobs:return False
            if dialog.__dict__.get('_contents_error'):raise dialog._contents_error
            if dialog.__dict__.get('_build_complete') is False:return False
            if settings:
                key=settings.tabs.stack.currentWidget().property('pageKey')
                if key in settings._page_errors:raise settings._page_errors[key]
                if key not in settings._built_pages:return False
            from .testlauf_geometry import opening_data, assert_opening
            measurement=dialog.__dict__.get('_open_measurement')
            if measurement:
                if not measurement.painted or measurement.pending:return False
                self.extra.update(opening_data(dialog,step) or {})
                assert_opening(self.extra,measurement.name,step)
            elif 'hoechstens_ms' in step:raise AssertionError(area+': Öffnungsmessung fehlt.')
            if settings is dialog and step.get('bereich')=='einstellungen' and step.get('seite')=='processing':
                from .ui.latency import opening_values
                if not click:
                    settings.tabs.set_page('connection');click['phase']='connection';return False
                if click['phase']=='connection':
                    if 'connection' not in settings._built_pages:return False
                    values=opening_values(settings._page_hosts['connection'].viewport())
                    if 'erstes_bild_ms' not in values:return False
                    settings.tabs.set_page('processing');click['phase']='paint';return False
                page=settings._page_hosts['processing'].viewport()
                values=opening_values(page)
                if 'erstes_bild_ms' not in values:return False
                self.extra['klick_ms']=values['erstes_bild_ms']
                if self.extra['klick_ms']>150:raise AssertionError(f'Dokumentenverarbeitung: Klick {self.extra["klick_ms"]:.2f} ms, höchstens 150 ms.')
            target=focus() if callable(focus) else focus or dialog
            if area == 'pdf_freigabe':
                from .ui.kit import Section
                from .ui.ocr_decision import OcrDecisionTexts
                sections = [section.title_label.text() for section in dialog.findChildren(Section)]
                choice = dialog.values().get('unreadable_action')
                self.extra['ocr_rueckfrage'] = dict(abschnitte=sections, vorauswahl=choice)
                protected = OcrDecisionTexts.tr("Protected (%Ln PDF(s))", "", 3)
                attachments = OcrDecisionTexts.tr("Attachments (%Ln PDF(s))", "", 1)
                if (protected not in sections or attachments not in sections
                        or choice != 'overlay'):
                    raise AssertionError('Gemeinsame OCR-Rückfrage oder empfohlene Vorauswahl fehlt.')
            if step.get('ablageformular'):
                from .testlauf_sichtung import check_placement_form, placement_form_data
                self.extra['ablageformular'] = placement_form_data(target)
                check_placement_form(self.extra['ablageformular'])
            if settings is dialog and step.get('bereich')=='einstellungen':
                self.extra['powershell_je_oeffnen'] = self.diagnostic_counts['powershell_probe'] - probes_before_open
                geometry=settings._surface_first_frame.measure()
                if geometry is None:return False
                self.extra.update(geometry)
                if geometry['verschiebung']>2:raise AssertionError('Einstellungen verschieben sich nach dem ersten Bild um mehr als 2 px.')
                previous=getattr(self,'_settings_left',{})
                key=(settings.width(),settings.font().pointSizeF())
                if key in previous and previous[key]!=geometry['inhalt_links']:raise AssertionError('Einstellungsseiten haben unterschiedliche linke Inhaltskanten.')
                previous[key]=geometry['inhalt_links'];self._settings_left=previous
            self.extra.update(bild=self.surface_picture(target,area),
                dauer_ms=round((time.perf_counter()-(started or time.perf_counter()))*1000,2))
            dialog.reject();self.surface_dialogs.discard(dialog)
            if settings and settings is not dialog:
                settings.reject();self.surface_dialogs.discard(settings)
                self.window.finish_settings(settings,settings.result())
            elif settings:self.window.finish_settings(settings,settings.result())
            return True
        self.wait_for(ready,30)

    def surface_step(self,step):
        w=self.window;area=step['bereich'];started=time.perf_counter()
        if self.followup_surface_step(step):
            return
        if area=='speicherort' and step.get('nas_ordner')=='verbunden':
            settings=w.prepare_settings('storage');self.surface_dialogs.add(settings);settings.show()
            def connected():
                if w.jobs:return False
                rows=getattr(settings,'windows_connections',())
                prefixes=sorted({'/'+row.remote.strip('\\').split('\\')[1] for row in rows if row.connected and len(row.remote.strip('\\').split('\\'))>=2})
                settings.reject();w.finish_settings(settings,settings.result());self.surface_dialogs.discard(settings)
                if not prefixes:
                    self.active['uebersprungen']=True
                    self.extra.update(uebersprungen=True,grund='Kein NAS-Ordner mit bestehender Windows-Verbindung vorhanden.')
                    return True
                self.extra['verbundener_nas_ordner']=prefixes[0]
                super(KitSurfaceSteps,self).surface_step(dict(step,nas_ordner=prefixes[0]))
                return False
            self.wait_for(connected,step.get('timeout_s',30))
        elif area=='trefferstatus':
            from PySide6.QtWidgets import QLabel
            from .testlauf_widgets import rect_data
            def inspect(dialog):
                summary=w.result_status.summary
                self.extra.update(status=summary.text(),details=[label.text() for label in dialog.findChildren(QLabel)],
                    status_geometrie=rect_data(summary.geometry()),details_knopf=rect_data(w.result_status.details_button.geometry()),
                    fortschritt_sichtbar=w.progress.isVisible(),fortschritt_min=w.progress.minimum(),fortschritt_max=w.progress.maximum(),
                    bild=self.surface_picture(dialog,area))
            self.dialog_inspector=inspect
            w.result_status.details_button.click()
            if self.dialog_inspector:
                self.dialog_inspector=None;raise AssertionError('Ergebnisdetails wurden nicht geöffnet.')
        elif area=='hauptfenster':
            def ready():
                if step.get('menue_ansicht'):
                    from .testlauf_sichtung import check_view_menu
                    view = w.application_menus[2]
                    view.aboutToShow.emit()
                    self.extra['menue_ansicht'] = check_view_menu(view)
                self.extra.update(bild=self.surface_picture(w,area));return True
            self.wait_for(ready)
        elif area=='einstellungen':
            def open_settings():
                from .testlauf_window_metrics import SettingsFirstFrame
                settings = w.prepare_settings(step['seite'])
                self.surface_dialogs.add(settings)
                old = settings.__dict__.get('_surface_first_frame')
                if old:
                    old.deleteLater()
                settings._surface_first_frame = SettingsFirstFrame(settings)
                settings.show()
                self.inspect_dialog(settings, area, started=time.perf_counter(), settings=settings, step=step)

            if step.get('vorbau_abwarten'):
                w.settingsFlow.warm_settings()
                dialog = w.settingsFlow.cached_dialog

                def prebuilt():
                    elapsed = time.perf_counter() - started
                    self.extra['vorbau_ms'] = round(elapsed * 1000, 2)
                    if dialog._page_errors:
                        raise next(iter(dialog._page_errors.values()))
                    if dialog._built_pages == dialog._page_hosts.keys():
                        open_settings()
                        return False
                    if elapsed >= 15:
                        raise TimeoutError('Die Einstellungsseiten sind nach 15 s nicht vorgebaut.')
                    return False

                self.wait_for(prebuilt, 16)
            else:
                open_settings()
        elif area=='meine_suchen':
            dialog=w.manage_saved_searches('history' if step['reiter']=='verlauf' else 'saved')
            if dialog is None:raise AssertionError('Meine Suchen wurde nicht geöffnet.')
            self.inspect_dialog(dialog,area,started=started)
        elif area=='suchbedingungen':
            def inspect(dialog):
                self.extra.update(**editor_data(dialog),bild=self.surface_picture(dialog,area))
            self.dialog_inspector=inspect
            w.edit_all_filters()
            if self.dialog_inspector:
                self.dialog_inspector=None;raise AssertionError('Suchbedingungen wurden nicht geöffnet.')
        elif area=='fenster_pruefen':
            name=step['name'];settings=None;focus=None
            if name == 'einrichtungshilfe':
                super().surface_step(dict(bereich='einrichtungshilfe', schritt=1))
                return
            if name=='oeffnen_rueckfrage':
                from .search.models import SearchHit
                from .ui.open_confirmation import confirm_remote_open
                from .preview.policy import open_limit
                limit = open_limit(w.config, 'online', home=getattr(w.service, 'network_home', False))
                size = ((limit or 0) + 1) * 1_000_000
                hit=SearchHit('Synthetische NAS-Datei.txt','/Synthetisch/Datei.txt','',False,size=size)
                self.extra['weg']=confirm_remote_open(w, (hit,), size, unknown_sizes=int(limit is None))
                if self.extra['weg']!='cancel' or not self.extra.get('oeffnen_abgebrochen'):
                    raise AssertionError('Die Öffnen-Rückfrage wurde nicht geprüft und abgebrochen.')
                self.extra['weg']='abbrechen'
                return
            if name in ('ocr_sprachen','ocr_ablage','abbyy'):
                settings=w.prepare_settings('programs' if name=='abbyy' else 'processing');self.surface_dialogs.add(settings);settings.show()
                def focus_panel():
                    panel=settings.extra_components.abbyy_tasks if name=='abbyy' else settings.ocr_languages if name=='ocr_sprachen' else settings.placement
                    if name=='ocr_sprachen':panel.button.setChecked(True)
                    elif name=='abbyy':settings.extra_components.table.setCurrentCell(settings.extra_components.keys.index('abbyy'),0)
                    return panel
                focus=focus_panel
                dialog=settings
            elif name=='ocr_sprachmodelle':
                settings=w.prepare_settings('programs');self.surface_dialogs.add(settings);settings.show()
                w.tool_updates.manage_languages('tesseract',parent=settings);dialog=w.tool_updates.models_dialog
            elif name=='pdf_freigabe':
                from .pdf_audit.analyzer import PdfResult
                from .ui.ocr_decision import ocr_decision
                dialog=ocr_decision(w, unreadable=(1, 1), attachment_files=1, replacing=True, protected=(
                    PdfResult('Beschränkung.pdf','none',protection='permissions',encrypted=True,restricted=True),
                    PdfResult('Passwort.pdf','uncheckable',protection='password',encrypted=True),
                    PdfResult('Signatur.pdf','none',protection='signature',signed=True),
                ))
                dialog.show()
            elif name=='pdf_pruefung':dialog=w.open_pdf_audit()
            elif name=='nas_pruefung':
                w.open_nas_check();dialog=w.nas_check_dialog
            elif name=='aehnliche_begriffe':dialog=w.manage_related_terms()
            elif name=='uebertragungen':w.transfers.show();dialog=w.transfers.dialog
            elif name=='lizenzen':
                settings=w.prepare_settings('programs');self.surface_dialogs.add(settings);settings.show();settings.show_licenses();dialog=settings.license_information
            else:
                settings=w.prepare_settings('storage');self.surface_dialogs.add(settings);settings.show()
                from .ui.mapping_dialog import MappingDialog
                dialog=MappingDialog(settings);dialog.show()
            self.inspect_dialog(dialog,name,started=started,settings=settings,focus=focus,step=step)
        else:super().surface_step(step)
