"""App-wide inspection through existing dialog and settings entry points."""
from .ui.latency import test_run_work, window_for
import time
from .test_run_storage_surface import StorageSurfaceSteps
from .test_run_followup_surface import FollowupSurfaceSteps
from .test_run_widgets import control_data,editor_data


class KitSurfaceSteps(FollowupSurfaceSteps, StorageSurfaceSteps):
    @test_run_work()
    def surface_picture(self,widget,area,suffix=''):
        from .test_run_window_metrics import window_metrics, assert_window_metrics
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
            from .test_run_geometry import opening_data, assert_opening
            measurement=dialog.__dict__.get('_open_measurement')
            if measurement:
                if not measurement.painted or measurement.pending:return False
                self.extra.update(opening_data(dialog,step) or {})
                assert_opening(self.extra,measurement.name,step)
            elif 'max_ms' in step:raise AssertionError(area+': the opening measurement is missing.')
            if settings is dialog and step.get('area')=='settings' and step.get('page')=='processing':
                from .ui.latency import opening_values
                if not click:
                    settings.tabs.set_page('connection');click['phase']='connection';return False
                if click['phase']=='connection':
                    if 'connection' not in settings._built_pages:return False
                    values=opening_values(settings._page_hosts['connection'].viewport())
                    if 'first_picture_ms' not in values:return False
                    settings.tabs.set_page('processing');click['phase']='paint';return False
                page=settings._page_hosts['processing'].viewport()
                values=opening_values(page)
                if 'first_picture_ms' not in values:return False
                self.extra['click_ms']=values['first_picture_ms']
                if self.extra['click_ms']>150:raise AssertionError(f'Document processing: click {self.extra["click_ms"]:.2f} ms, at most 150 ms.')
            target=focus() if callable(focus) else focus or dialog
            if area == 'pdf_share':
                from .ui.kit import Section
                from .ui.ocr_decision import OcrDecisionTexts
                sections = [section.title_label.text() for section in dialog.findChildren(Section)]
                choice = dialog.values().get('unreadable_action')
                self.extra['ocr_confirmation'] = dict(sections=sections, preselection=choice)
                protected = OcrDecisionTexts.tr("Protected (%Ln PDF(s))", "", 3)
                attachments = OcrDecisionTexts.tr("Attachments (%Ln PDF(s))", "", 1)
                if (protected not in sections or attachments not in sections
                        or choice != 'overlay'):
                    raise AssertionError('The shared OCR question or the recommended preselection is missing.')
            if step.get('placement_form'):
                from .test_run_review import check_placement_form, placement_form_data
                self.extra['placement_form'] = placement_form_data(target)
                check_placement_form(self.extra['placement_form'])
            if settings is dialog and step.get('area')=='settings':
                self.extra['powershell_per_opening'] = self.diagnostic_counts['powershell_probe'] - probes_before_open
                geometry=settings._surface_first_frame.measure()
                if geometry is None:return False
                self.extra.update(geometry)
                if geometry['shift']>2:raise AssertionError('The settings move by more than 2 px after the first picture.')
                previous=getattr(self,'_settings_left',{})
                key=(settings.width(),settings.font().pointSizeF())
                if key in previous and previous[key]!=geometry['content_left']:raise AssertionError('The settings pages have different left content edges.')
                previous[key]=geometry['content_left'];self._settings_left=previous
            self.extra.update(picture=self.surface_picture(target,area),
                duration_ms=round((time.perf_counter()-(started or time.perf_counter()))*1000,2))
            dialog.reject();self.surface_dialogs.discard(dialog)
            if settings and settings is not dialog:
                settings.reject();self.surface_dialogs.discard(settings)
                self.window.finish_settings(settings,settings.result())
            elif settings:self.window.finish_settings(settings,settings.result())
            return True
        self.wait_for(ready,30)

    def surface_step(self,step):
        w=self.window;area=step['area'];started=time.perf_counter()
        if self.followup_surface_step(step):
            return
        if area=='storage_location' and step.get('nas_folder')=='connected':
            settings=w.prepare_settings('storage');self.surface_dialogs.add(settings);settings.show()
            def connected():
                if w.jobs:return False
                rows=getattr(settings,'windows_connections',())
                prefixes=sorted({'/'+row.remote.strip('\\').split('\\')[1] for row in rows if row.connected and len(row.remote.strip('\\').split('\\'))>=2})
                settings.reject();w.finish_settings(settings,settings.result());self.surface_dialogs.discard(settings)
                if not prefixes:
                    self.active['skipped']=True
                    self.extra.update(skipped=True,reason='There is no NAS folder with an existing Windows connection.')
                    return True
                self.extra['connected_nas_folder']=prefixes[0]
                super(KitSurfaceSteps,self).surface_step(dict(step,nas_folder=prefixes[0]))
                return False
            self.wait_for(connected,step.get('timeout_s',30))
        elif area=='result_status':
            from PySide6.QtWidgets import QLabel
            from .test_run_widgets import rect_data
            def inspect(dialog):
                summary=w.result_status.summary
                self.extra.update(status=summary.text(),details=[label.text() for label in dialog.findChildren(QLabel)],
                    status_geometry=rect_data(summary.geometry()),details_button=rect_data(w.result_status.details_button.geometry()),
                    progress_visible=w.progress.isVisible(),progress_min=w.progress.minimum(),progress_max=w.progress.maximum(),
                    picture=self.surface_picture(dialog,area))
            self.dialog_inspector=inspect
            w.result_status.details_button.click()
            if self.dialog_inspector:
                self.dialog_inspector=None;raise AssertionError('The result details were not opened.')
        elif area=='main_window':
            def ready():
                if step.get('menu_view'):
                    from .test_run_review import check_view_menu
                    view = w.application_menus[2]
                    view.aboutToShow.emit()
                    self.extra['menu_view'] = check_view_menu(view)
                self.extra.update(picture=self.surface_picture(w,area));return True
            self.wait_for(ready)
        elif area=='settings':
            def open_settings():
                from .test_run_window_metrics import SettingsFirstFrame
                settings = w.prepare_settings(step['page'])
                self.surface_dialogs.add(settings)
                old = settings.__dict__.get('_surface_first_frame')
                if old:
                    old.deleteLater()
                settings._surface_first_frame = SettingsFirstFrame(settings)
                settings.show()
                self.inspect_dialog(settings, area, started=time.perf_counter(), settings=settings, step=step)

            if step.get('await_preparation'):
                w.settingsFlow.warm_settings()
                dialog = w.settingsFlow.cached_dialog

                def prebuilt():
                    elapsed = time.perf_counter() - started
                    self.extra['preparation_ms'] = round(elapsed * 1000, 2)
                    if dialog._page_errors:
                        raise next(iter(dialog._page_errors.values()))
                    if dialog._built_pages == dialog._page_hosts.keys():
                        open_settings()
                        return False
                    if elapsed >= 15:
                        raise TimeoutError('The settings pages are not prebuilt after 15 s.')
                    return False

                self.wait_for(prebuilt, 16)
            else:
                open_settings()
        elif area=='my_searches':
            dialog=w.manage_saved_searches('history' if step['tab']=='history' else 'saved')
            if dialog is None:raise AssertionError('My searches was not opened.')
            self.inspect_dialog(dialog,area,started=started)
        elif area=='search_conditions':
            def inspect(dialog):
                self.extra.update(**editor_data(dialog),picture=self.surface_picture(dialog,area))
            self.dialog_inspector=inspect
            w.edit_all_filters()
            if self.dialog_inspector:
                self.dialog_inspector=None;raise AssertionError('The search conditions were not opened.')
        elif area=='check_windows':
            name=step['name'];settings=None;focus=None
            if name == 'setup_guide':
                super().surface_step(dict(area='setup_guide', step=1))
                return
            if name=='open_confirmation':
                from .search.models import SearchHit
                from .ui.open_confirmation import confirm_remote_open
                from .preview.policy import open_limit
                limit = open_limit(w.config, 'online', home=getattr(w.service, 'network_home', False))
                size = ((limit or 0) + 1) * 1_000_000
                hit=SearchHit('Synthetische NAS-Datei.txt','/Synthetisch/Datei.txt','',False,size=size)
                self.extra['way']=confirm_remote_open(w, (hit,), size, unknown_sizes=int(limit is None))
                if self.extra['way']!='cancel' or not self.extra.get('open_canceled'):
                    raise AssertionError('The question before opening was not checked and canceled.')
                self.extra['way']='cancel'
                return
            if name in ('ocr_languages','ocr_downloads','abbyy'):
                settings=w.prepare_settings('programs' if name=='abbyy' else 'processing');self.surface_dialogs.add(settings);settings.show()
                def focus_panel():
                    panel=settings.extra_components.abbyy_tasks if name=='abbyy' else settings.ocr_languages if name=='ocr_languages' else settings.placement
                    if name=='ocr_languages':panel.button.setChecked(True)
                    elif name=='abbyy':settings.extra_components.table.setCurrentCell(settings.extra_components.keys.index('abbyy'),0)
                    return panel
                focus=focus_panel
                dialog=settings
            elif name=='ocr_language_models':
                settings=w.prepare_settings('programs');self.surface_dialogs.add(settings);settings.show()
                w.tool_updates.manage_languages('tesseract',parent=settings);dialog=w.tool_updates.models_dialog
            elif name=='pdf_share':
                from .pdf_audit.analyzer import PdfResult
                from .ui.ocr_decision import ocr_decision
                dialog=ocr_decision(w, unreadable=(1, 1), attachment_files=1, replacing=True, protected=(
                    PdfResult('Beschränkung.pdf','none',protection='permissions',encrypted=True,restricted=True),
                    PdfResult('Passwort.pdf','uncheckable',protection='password',encrypted=True),
                    PdfResult('Signatur.pdf','none',protection='signature',signed=True),
                ))
                dialog.show()
            elif name=='pdf_check':dialog=w.open_pdf_audit()
            elif name=='nas_check':
                w.open_nas_check();dialog=w.nas_check_dialog
            elif name=='similar_terms':dialog=w.manage_related_terms()
            elif name=='transfers':w.transfers.show();dialog=w.transfers.dialog
            elif name=='licenses':
                settings=w.prepare_settings('programs');self.surface_dialogs.add(settings);settings.show();settings.show_licenses();dialog=settings.license_information
            else:
                settings=w.prepare_settings('storage');self.surface_dialogs.add(settings);settings.show()
                from .ui.mapping_dialog import MappingDialog
                dialog=MappingDialog(settings);dialog.show()
            self.inspect_dialog(dialog,name,started=started,settings=settings,focus=focus,step=step)
        else:super().surface_step(step)
