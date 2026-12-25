"""Read-only acceptance actions using production controls and measured events."""
from .test_run_wait import wait_ms  # instead of QTest.qWait
from .ui.latency import test_run_work
import time
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPainter
from PySide6.QtTest import QTest
from .errors import ConfigurationError
from .test_run_kit_surface import KitSurfaceSteps
from .test_run_widgets import rect_data


class InspectionActions(KitSurfaceSteps):
    def inspection_action(self, step):
        action=step['action'];w=self.window
        if action == 'language_menu':
            from .test_run_44_43_a import language_menu_step

            language_menu_step(self)
        elif action in ('language_check', 'text_comparison', 'language_restart'):
            from .test_run_44_43_a import restart_step, window_step

            (restart_step if action == 'language_restart' else window_step)(self, step)
        elif action in ('settings_height', 'result_filters_5000', 'manual', 'ocr_reaction'):
            from . import test_run_0421

            if action == 'settings_height':
                test_run_0421.settings_height_step(self, step['page'])
            elif action == 'result_filters_5000':
                test_run_0421.result_filter_step(self)
            elif action == 'manual':
                test_run_0421.handbook_step(self)
            else:
                test_run_0421.overlay_step(self)
        elif action == 'accounts_inventory':
            from .test_run_0440 import account_data_step
            self.extra.update(account_data_step())
        elif action == 'accounts_sessions':
            from .test_run_0440 import account_sessions_step
            self.extra.update(account_sessions_step())
        elif action == 'accounts_bindings':
            from .test_run_0440 import account_bindings_step
            from .ui.latency import test_run_work
            with test_run_work():
                self.extra.update(account_bindings_step())
        elif action == 'accounts_open_routes':
            from .test_run_0440 import account_routes_step
            self.extra.update(account_routes_step())
        elif action == 'accounts_browser_profiles':
            from .test_run_0440 import account_browser_step
            self.extra.update(account_browser_step())
        elif action == 'accounts_switch':
            from .test_run_0440 import account_switch_step
            account_switch_step(self)
        elif action == 'accounts_search':
            from .test_run_0440 import account_live_search_step, account_search_step
            from .ui.latency import test_run_work
            with test_run_work():
                self.extra['synthetic'] = account_search_step()
                account_live_search_step(self, step.get('search_text', ''))
        elif action == 'accounts_reports':
            from .test_run_0440 import account_report_step
            self.extra.update(account_report_step())
        elif action == 'photos_mapping':
            from .test_run_photos import photo_live_mapping_step, photo_mapping_step
            self.extra['synthetic'] = photo_mapping_step()
            photo_live_mapping_step(self, step.get('file_path', ''))
        elif action == 'photos_file_information':
            from .test_run_photos import photo_details_step, photo_live_details_step
            self.extra['synthetic'] = photo_details_step()
            photo_live_details_step(self, step.get('file_path', ''))
        elif action == 'photos_error_cases':
            from .test_run_photos import photo_failure_step
            self.extra.update(photo_failure_step())
        elif action in ('map_tiles', 'map_view', 'map_detach_while_loading', 'map_album'):
            from .test_run_photo_map import live_map_step, map_detach_loading_step, map_step, tiles_step
            if action == 'map_tiles':
                self.extra.update(tiles_step())
            elif action == 'map_view':
                map_step(self)
            elif action == 'map_detach_while_loading':
                map_detach_loading_step(self)
            else:
                live_map_step(self, step.get('album', ''))
        elif action in ('map_start', 'map_during_search'):
            from .test_run_map_start import map_during_search_step, map_start_step
            if action == 'map_start':
                map_start_step(self)
            else:
                map_during_search_step(self)
        elif action == 'photos_sidebar':
            from .test_run_addendum_l import photo_sidebar_step
            self.extra.update(photo_sidebar_step())
        elif action == 'network_share_account':
            from .test_run_addendum_l import share_account_step
            self.extra.update(share_account_step())
        elif action == 'suggestions_all_corrections':
            from .test_run_addendum_l import suggestion_rows_step
            self.extra.update(suggestion_rows_step(self.window))
        elif action == 'search_words':
            from .test_run_addendum_l import search_words_step
            self.extra.update(search_words_step())
        elif action == 'storage_locations_account_switch':
            from .test_run_addendum_l import storage_switch_step
            self.extra.update(storage_switch_step())
        elif action == 'storage_locations_page':
            from .test_run_addendum_l import storage_page_step
            self.extra.update(storage_page_step())
        elif action == 'storage_location_dialog':
            from .test_run_addendum_l import mapping_dialog_step
            self.extra.update(mapping_dialog_step())
        elif action == 'network_shares_tool':
            from .test_run_addendum_l import shares_tool_step
            self.extra.update(shares_tool_step())
        elif action == 'photos_accounts':
            from .test_run_addendum_l import photos_accounts_step
            self.extra.update(photos_accounts_step())
        elif action == 'search_words_limited':
            from .test_run_addendum_p import search_words_limits_step
            self.extra.update(search_words_limits_step())
        elif action == 'map_result_filters':
            from .test_run_addendum_p import map_filters_step
            self.extra.update(map_filters_step(self))
        elif action == 'search_button_width':
            from .test_run_addendum_p import search_button_width_step
            self.extra.update(search_button_width_step())
        elif action == 'suggestion_list_correction':
            from .test_run_addendum_p import typing_list_correction_step
            self.extra.update(typing_list_correction_step(self))
        elif action == 'real_search_words':
            from .test_run_real_way import search_words_step
            self.extra.update(search_words_step(self, step))
        elif action in ('operators_function', 'real_operators_function'):
            from .test_run_44_o1 import action as operator_step
            operator_step(self, step)
        elif action in ('operators_help', 'operators_argument', 'operators_error', 'operators_formula',
                        'operators_wrap', 'operators_pair', 'operators_wildcard'):
            from .test_run_44_o2 import action as operator_ui_step
            operator_ui_step(self, step)
        elif action in ('operators_name_list', 'operators_context_menu', 'operators_scope', 'terms_filter'):
            # Real way with keys, measured values from the widget tree.
            from .test_run_44_v import action as rework_44_step
            rework_44_step(self, step)
        elif action in ('operators_terms', 'operators_terms_menu', 'real_operators_terms'):
            from .test_run_44_o3 import action as operator_term_step
            operator_term_step(self, step)
        elif action == 'real_network':
            from .test_run_real_way import network_step
            self.extra.update(network_step(self, step))
        elif action in WIE_GETIPPT_STEPS:
            # "Use as typed" (plan 0481); echt_* with probes to the NAS (read-only).
            from . import test_run_as_typed as as_typed
            self.extra.update(getattr(as_typed, WIE_GETIPPT_STEPS[action])(self, step))
        elif action in SCHREIBWEISEN_STEPS:
            # Spellings in filenames (plan 0490); echt_* on the NAS (read-only).
            from . import test_run_spellings as spellings
            self.extra.update(getattr(spellings, SCHREIBWEISEN_STEPS[action])(self, step))
        elif action in LADEN_STEPS:
            # Loading and memory (plan 0530); echt_* on the NAS (read-only).
            from . import test_run_loading as loading
            self.extra.update(getattr(loading, LADEN_STEPS[action])(self, step))
        elif action in SCHREIBWEISEN_INHALT_STEPS:
            # Spellings in the content (plan 0520); echt_* on the NAS (read-only).
            from . import test_run_content_spellings as spellings_content
            self.extra.update(getattr(spellings_content, SCHREIBWEISEN_INHALT_STEPS[action])(self, step))
        elif action in ('match', 'real_match'):
            from . import test_run_match

            measure = test_run_match.fixture_step if action == 'match' else test_run_match.real_step
            self.extra.update(measure(self, step))
        elif action in SUCHWOERTER_STEPS:
            # Search words (plan 0480): generated dictionary, staged search service, no traces.
            from . import test_run_search_words as search_words
            self.extra.update(getattr(search_words, SUCHWOERTER_STEPS[action])(self, step))
        elif action == 'spellcheck_build':
            from .test_run_spellcheck import setup_step
            self.extra.update(setup_step(self, step))
        elif action == 'spellcheck_cases':
            from .test_run_spellcheck import cases_step
            self.extra.update(cases_step(self, step))
        elif action == 'spellcheck_languages':
            from .test_run_real_way import spelling_languages_step
            self.extra.update(spelling_languages_step(self, step))
        elif action in ('word_line_empty', 'history_while_typing', 'word_menu_before_search', 'network_restart',
                        'storage_locations_sign_ins', 'network_program_start', 'search_button_running_search'):
            # Search line, word menu, typing list and network sign-ins.
            from . import test_run_round_0460g as runde
            step_function = {'word_line_empty': runde.word_line_empty_step,
                             'history_while_typing': runde.history_typing_step,
                             'word_menu_before_search': runde.word_menu_before_search_step,
                             'network_restart': runde.network_restart_step,
                             'storage_locations_sign_ins': runde.storage_logins_step,
                             'network_program_start': runde.autoconnect_step,
                             'search_button_running_search': runde.search_button_running_step}[action]
            self.extra.update(step_function(self))
        elif action == 'real_map':
            from .test_run_real_way import map_step
            self.extra.update(map_step(self, step))
        elif action == 'close_subprocess':
            from .test_run_closing import subprocess_close_step
            subprocess_close_step(self, step)
        elif action in ('stall_kind', 'real_stall', 'sort_load', 'tls_context', 'network_location'):
            from .test_run_stalls import (
                real_stall_step, stall_kind_step, network_location_step, sort_load_step, tls_context_step,
            )
            measure = {'stall_kind': stall_kind_step, 'real_stall': real_stall_step,
                       'sort_load': sort_load_step, 'tls_context': tls_context_step,
                       'network_location': network_location_step}
            measure[action](self, step)
        elif action in ('splash', 'real_start'):
            # Splash screen and start measurement (plan 0500c) through separate processes.
            from .test_run_splash import real_start_step, splash_step
            (splash_step if action == 'splash' else real_start_step)(self, step)
        elif action == 'share_diagnosis':
            from .test_run_45_p import share_diagnosis_step
            share_diagnosis_step(self)
        elif action == 'terms_unchanged':
            from .test_run_addendum_p import terms_unchanged_step
            self.extra.update(terms_unchanged_step(self))
        elif action == 'network_shares_accounts':
            from .test_run_addendum_p import network_shares_accounts_step
            self.extra.update(network_shares_accounts_step())
        elif action == 'connect_without_password':
            from .test_run_addendum_p import connect_without_password_step
            self.extra.update(connect_without_password_step())
        elif action in ('k_cancellation_empty', 'k_third_click', 'k_notice_mapping', 'k_empty_section'):
            from .test_run_44_k import run_step  # plan 0620
            self.extra.update(run_step(self, action))
        elif action in ('b_terms_groups', 'b_terms_real'):
            from .test_run_44_b import run_step  # plan 0610
            self.extra.update(run_step(self, action, step))
        elif action == 'photos_two_searches':
            from .test_run_addendum_n import photos_two_searches_step
            self.extra.update(photos_two_searches_step(self))
        elif action == 'universal_outage':
            from .test_run_addendum_n import universal_failure_step
            self.extra.update(universal_failure_step(self))
        elif action == 'smb_deviations':
            from .test_run_addendum_n import smb_deviations_step
            self.extra.update(smb_deviations_step())
        elif action == 'smb_owner':
            from .test_run_addendum_l import smb_owner_step
            self.extra.update(smb_owner_step())
        elif action == 'separate_mapping':
            from .test_run_addendum_l import mapping_disconnect_step
            self.extra.update(mapping_disconnect_step())
        elif action == 'spellcheck_start':
            from .test_run_addendum_l import spelling_start_step
            self.extra.update(spelling_start_step())
        elif action == 'manage_nas':
            from .test_run_0441 import nas_management_step
            self.extra.update(nas_management_step())
        elif action == 'spellcheck_settings':
            from .test_run_0441 import spelling_settings_step
            self.extra.update(spelling_settings_step())
        elif action == 'spelling_note':
            from .test_run_0441 import spelling_notice_step
            self.extra.update(spelling_notice_step())
        elif action == 'result_filters_sidebar':
            from .test_run_0441 import result_filter_sidebar_step
            from .ui.latency import test_run_work
            with test_run_work():
                self.extra.update(result_filter_sidebar_step())
        elif action == 'accounts_view':
            from .test_run_0441 import account_layout_step
            account_layout_step(self)
        elif action == 'setup_overview':
            from .test_run_0441 import setup_overview_step
            setup_overview_step(self)
        elif action == 'add_account':
            from .test_run_0441 import add_account_step
            add_account_step(self)
        elif action == 'accounts_start':
            from .test_run_0441 import startup_accounts_step
            self.extra.update(startup_accounts_step())
        elif action == 'previews_filtered':
            from .test_run_0441 import filtered_preview_batch_step
            filtered_preview_batch_step(self)
        elif action == 'accounts_storage_locations':
            from .test_run_0441 import storage_accounts_step
            self.extra.update(storage_accounts_step())
        elif action == 'nas_connection':
            from .test_run_0441 import nas_settings_step
            self.extra.update(nas_settings_step())
        elif action == 'terms_real':
            from .test_run_vocabulary import installed_vocabulary_step
            installed_vocabulary_step(self)
        elif action == 'wikdict_read_again':
            from .test_run_0430_evening import wikdict_reimport_step
            self.extra.update(wikdict_reimport_step())
        elif action == 'protocol_change_lock':
            from .test_run_0440 import diagnostic_rollover_step
            self.extra.update(diagnostic_rollover_step())
        elif action == 'photos_rating':
            from .test_run_photos import photo_rating_step
            self.extra.update(photo_rating_step())
        elif action == 'photos_directory':
            from .test_run_photos import photo_inventory_step
            self.extra.update(photo_inventory_step())
        elif action == 'photos_albums':
            from .test_run_photos import photo_album_step
            self.extra.update(photo_album_step())
        elif action == 'photos_diff':
            from .test_run_photos import photo_diff_step
            self.extra.update(photo_diff_step())
        elif action == 'photos_thumbnail':
            from .test_run_photos import photo_thumbnail_step
            self.extra.update(photo_thumbnail_step())
        elif action == 'photos_rights':
            from .test_run_photos import photo_permissions_step
            self.extra.update(photo_permissions_step())
        elif action == 'photos_parallel':
            from .test_run_photos import photo_parallel_step
            photo_parallel_step(self)
        elif action == 'photos_file_pair':
            from .test_run_photos import photo_pair_step
            self.extra.update(photo_pair_step())
        elif action == 'photos_search':
            from .test_run_photos import photo_live_search_step, photo_search_step
            self.extra['synthetic'] = photo_search_step()
            photo_live_search_step(self, step.get('tag', ''))
        elif action == 'start_input':
            from .test_run_startup import check_startup_typing
            check_startup_typing(self)
        elif action in ('type_in_search_field', 'sense_groups'):
            from . import test_run_0430_evening
            if action == 'type_in_search_field':
                test_run_0430_evening.typing_step(self)
            else:
                test_run_0430_evening.meaning_step(self)
        elif action == 'spelling_correction':
            from .test_run_0430 import spelling_step
            spelling_step(self)
        elif action in {'openthesaurus_synonyms', 'results_load_more_3000', 'dictionary_programs'}:
            from . import test_run_0430
            if action == 'openthesaurus_synonyms':
                test_run_0430.open_thesaurus_step(self)
            elif action == 'results_load_more_3000':
                test_run_0430.append_results_step(self, step)
            else:
                test_run_0430.dictionary_programs_step(self)
        elif action in {'ocr_automatic', 'ocr_char_mapping', 'libreoffice_thesauri', 'dictionary_suggestions'}:
            from . import test_run_0430

            if action == 'ocr_automatic':
                test_run_0430.ocr_policy_step(self)
            elif action == 'ocr_char_mapping':
                test_run_0430.repair_step(self)
            elif action == 'libreoffice_thesauri':
                test_run_0430.thesauri_step(self)
            else:
                test_run_0430.vocabulary_step(self)
        elif action == 'word_forms_without_dictionary':
            from .search.related_terms import word_forms

            expected = {
                'Lehrerin': 'Lehrerinnen', 'Pianistin': 'Pianistinnen',
                'Demonstrantin': 'Demonstrantinnen', 'Studentin': 'Studentinnen',
                'Lohn': 'Löhne', 'Arzt': 'Ärzte', 'Flug': 'Flüge', 'Zug': 'Züge',
                'Gast': 'Gäste', 'Rat': 'Räte', 'Platz': 'Plätze', 'Saft': 'Säfte',
                'Topf': 'Töpfe', 'Termin': None, 'Benzin': None, 'Magazin': None,
                'Kamin': None, 'Flaum': None, 'Tee': None,
            }
            started = time.perf_counter()
            forms = {word: word_forms(word) for word in expected}
            self.extra.update(word_forms=forms, duration_ms=(time.perf_counter() - started) * 1000)
            for word, first in expected.items():
                if next(iter(forms[word]), None) != first:
                    raise AssertionError(f'Unexpected word forms for {word}: {forms[word]}')
        elif action=='result_filters':self.result_filter_step(step)
        elif action=='cancel_search':self.cancel_search_step(step)
        elif action=='search_help':
            if step['state']=='close':
                if w._help_popup is not None: w._help_popup.hide()
                self.extra['visible']=False
            else:
                if w._help_popup is not None: w._help_popup.hide()
                w.search_input.help_action.trigger()
                def ready():
                    popup=w._help_popup
                    self.extra.update(visible=popup.isVisible(),content_height=popup.content_height(),
                        scroll_bar=popup.scroll.verticalScrollBar().isVisible(),picture=self.surface_picture(popup,'search_help'),
                        search_help_geometry=[r for r in self.diagnostic_events[self.diagnostic_cursor:] if r['event']=='search_help_geometry'])
                    return popup.isVisible()
                self.wait_for(ready)
        elif action=='dialog':self.dialog_step(step)
        elif action=='drag_divider':self.drag_step(step)
        elif action=='preview_layout':
            w.preview_button.setChecked(True);w.set_preview_position({'right':'right','bottom':'bottom'}[step['value']])
            pane=w.preview
            old=(pane.minimumWidth(),pane.maximumWidth(),pane.information_mode)
            if 'width' in step:pane.setFixedWidth(step['width'])
            if 'information' in step:
                pane.details_button.setChecked(True)
                pane.set_information_mode(step['information'],save=False)
            if 'tab' in step:
                pane.set_information_mode('tabs',save=False)
                w.preview.details_button.setChecked(True)
                w.preview.tabs.setCurrentWidget(w.preview.details if step['tab']=='information' else w.preview.preview_frame)
            def ready():
                pane=w.preview
                try:
                    pane.set_layout(pane.preview_layout)
                    self.extra.update(document_visible=pane.preview_frame.isVisible(),information_visible=pane.details.isVisible(),
                        tab=pane.tabs.currentIndex(),picture=self.surface_picture(w,'preview-layout'))
                    if 'information' in step:
                        tabs=[pane.tabs.tabText(i) for i in range(pane.tabs.count())] if pane.tabs.isVisible() else []
                        content=pane.notice if pane.notice.isVisible() else pane.tabs if pane.tabs.isVisible() else pane.splitter
                        gap=content.mapTo(pane,QPoint()).y()-(pane.toolbar.mapTo(pane,QPoint()).y()+pane.toolbar.height())
                        self.extra.update(tab=tabs,distance_top=gap,preview_width=pane.width(),information=step['information'])
                        tabbed = step['information'] == 'tabs' or step['information'] == 'auto' and pane.width() < 720
                        expected = [pane.preview_frame, pane.details] if tabbed else []
                        pages = [pane.tabs.widget(i) for i in range(pane.tabs.count())] if pane.tabs.isVisible() else []
                        if pages != expected:
                            raise AssertionError('Unexpected tabs in the preview.')
                        if gap>8:raise AssertionError(f'Margin above the preview content: {gap} px, at most 8 px.')
                finally:
                    if 'width' in step:pane.setMinimumWidth(old[0]);pane.setMaximumWidth(old[1])
                    if 'information' in step or 'tab' in step:pane.set_information_mode(old[2],save=False)
                return True
            self.wait_for(ready)
        elif action=='office_sequence':self.office_sequence(step)
        elif action=='end':
            self.reset_test_filters()
            self.extra['close_step']=[];self.extra['close_timeout']=[]
            self.close_requested_by_runner = True
            self.window.close()
            def ready():
                if self.extra['close_timeout']:raise TimeoutError('close_timeout')
                return any(r.get('step')=='destroy_window' for r in self.extra['close_step'])
            self.wait_for(ready,8)
        else:return False
        return True

    def cancel_search_step(self,step):
        """Start and immediately cancel through the real search button."""
        w=self.window;state={}
        def ready():
            if not self.idle():return False
            if 'rows' not in state:
                started=time.perf_counter()
                if not w.search_button.isEnabled():raise ConfigurationError('The interface does not allow this search draft.')
                w.search_button.click();self.wire_tasks()
                self.extra['button_running']=w.search_button.text()
                if w.search_bar.search_button_mode() != 'cancel':raise AssertionError('The search button does not offer to cancel.')
                w.search_button.click()
                self.extra.update(canceled=w.search_aborted,button_afterwards=w.search_button.text(),status=w.status.text(),
                    duration_ms=round((time.perf_counter()-started)*1000,2))
                if not w.search_aborted or w.search_bar.search_button_mode() == 'cancel':raise AssertionError('Canceling the search had no effect.')
                state['rows']=tuple(w.model.rows)
                return False
            self.extra['delayed_results_discarded']=tuple(w.model.rows)==state['rows']
            if not self.extra['delayed_results_discarded']:raise AssertionError('A canceled search added results afterwards.')
            return True
        self.wait_for(ready,step.get('timeout_s',60))

    def result_filter_step(self,step):
        w=self.window;panel=w.filters;values=step['values'];area=step['section']
        if step.get('reset'):panel.reset_button.click()
        if area=='file_type':
            allowed=set(panel.categories.checkboxes)|set(panel.extension_choices.checkboxes)
            if set(values)-allowed:raise ConfigurationError('Unknown file type in the loaded results.')
            from dataclasses import replace
            endings=set(v for v in values if v not in panel.categories.checkboxes)
            for value in values:
                if value in panel.categories.checkboxes:endings.update(panel.group_members(value))
            panel.restore(replace(panel.values(),extensions=', '.join(sorted(endings)),categories=tuple(v for v in values if v in panel.categories.checkboxes and not panel.group_members(v))))
        elif area=='nas_folder':
            if any(v not in panel.shares.checkboxes and v not in panel.shares.folder_counts for v in values):raise ConfigurationError('Unknown NAS folder in the loaded results.')
            panel.shares.selected_shares={v for v in values if v in panel.shares.checkboxes}
            panel.shares.selected_folders={v for v in values if v in panel.shares.folder_counts}
            panel.shares.excluded_folders.clear();panel.shares.update_states();panel.notify()
        elif area=='availability':panel.availability.set_values(values);panel.notify()
        else:
            panel.set_match_sources(tuple(key for key in values if key != 'all'))
            panel.notify()
        ending = step.get('enter_extension')
        if ending is not None:
            panel.extra.set_expanded(True)
            QTest.keyClicks(panel.extensions, ending)
        def ready():
            if panel.extension_timer.isActive() or w.filter_timer.isActive():return False
            if ending is not None:
                self.extra['entered_extension'] = panel.extensions.text()
                self.extra['effective_extensions'] = w.proxy.filters.extensions
                if panel.extensions.text() != ending or w.proxy.filters.extensions != ending.casefold():
                    raise AssertionError('The entered extension was split or not taken over.')
            from .test_run_surface import result_filter_geometry
            self.extra.update(result_filter_geometry(panel),visible_results=w.proxy.visible_hits,
                chips=[panel.chips.itemAt(i).widget().label.text() for i in range(panel.chips.count())],
                sentence=panel.scope.text(),picture=self.surface_picture(panel,'result_filters'))
            if step.get('chips_empty') and self.extra['chips']:raise AssertionError('The result filters unexpectedly contain active chips.')
            return True
        self.wait_for(ready)

    def dialog_step(self,step):
        w=self.window;started=time.perf_counter();name=step['name']
        settings=w.prepare_settings('storage');self.surface_dialogs.add(settings);settings.show()
        from .ui.mapping_dialog import MappingDialog
        from .ui.network_shares_dialog import NetworkSharesDialog
        prefix=step.get('nas_folder','')
        if name=='network_shares':dialog=NetworkSharesDialog(settings,prefix=prefix)
        elif name=='storage_location_edit':
            rows=[(row,kind) for kind,mappings in (('local',settings.config.local_mappings),('SMB',settings.config.smb_mappings)) for row in mappings if not prefix or row.share_prefix==prefix]
            if not rows:settings.reject();raise ConfigurationError('There is no saved storage location to edit.')
            row,kind=rows[0];dialog=MappingDialog(settings,row.share_prefix,row.windows_root,kind)
        else:dialog=MappingDialog(settings,prefix)
        self.surface_dialogs.add(dialog);dialog.show()
        def ready():
            kinds={'nas_tree','storage_windows','mapping_connections','mapping_sessions','windows_shares_fast','windows_shares','share_access'}
            if any(task.kind in kinds for task in w.jobs.values()):return False
            if getattr(dialog,'check_timer',None) and (dialog.check_timer.isActive() or dialog.identifier is not None):return False
            self.extra.update(duration_ms=round((time.perf_counter()-started)*1000,2),
                tree=[dict(folder=item.text(0),state=item.text(1)) for item in dialog.tree.items()],picture=self.surface_picture(dialog,name))
            line=getattr(dialog,'account_line',None)
            if line is not None:self.extra['account']=line.link.text_value() if line.isVisibleTo(dialog) else ''
            if name=='network_shares':self.extra.update(drives=[dialog.letter.itemText(i) for i in range(dialog.letter.count())],address=dialog.address.currentText())
            else:self.extra.update(form=dict(nas_folder=dialog.prefix.text(),windows_path=dialog.root.text(),access_kind=dialog.kind.currentData()))
            dialog.reject();settings.reject();w.finish_settings(settings,settings.result())
            self.surface_dialogs.discard(dialog);self.surface_dialogs.discard(settings);return True
        self.wait_for(ready,step.get('timeout_s',30))

    def drag_step(self,step):
        w=self.window;split={'list_preview':w.right_splitter,'filter_list':w.splitter,'preview_info':w.preview.splitter}[step['divider']]
        handle=split.handle(1)
        if not handle.isVisible():raise ConfigurationError('The requested splitter is not visible.')
        @test_run_work()
        def image():return w.grab().toImage()
        origin=handle.mapToGlobal(handle.rect().center());before=image()
        affected=split.rect().translated(split.mapTo(w,QPoint()))
        horizontal=split.orientation()==Qt.Orientation.Horizontal
        @test_run_work()
        def outside(image):
            result=image.copy();painter=QPainter(result);painter.fillRect(affected,Qt.GlobalColor.black);painter.end();return result
        baseline=outside(before);frames=[]
        QTest.mousePress(handle,Qt.MouseButton.LeftButton,pos=handle.rect().center())
        try:
            for index in range(1,step['steps']+1):
                delta=round(step['pixel']*index/step['steps'])
                QTest.mouseMove(handle,handle.mapFromGlobal(origin+QPoint(delta if horizontal else 0,0 if horizontal else delta)))
                wait_ms(step.get('pause_ms',100))
                if index==step['steps']//2:
                    frames.append(dict(picture=self.surface_picture(w,'drag','-mitte'),outside_unchanged=outside(image())==baseline))
        finally:QTest.mouseRelease(handle,Qt.MouseButton.LeftButton,pos=handle.rect().center())
        def ready():
            self.extra.update(splitter_drag=[r for r in self.diagnostic_events[self.diagnostic_cursor:] if r['event']=='splitter_drag'],
                pictures=frames,picture=self.surface_picture(w,'drag','-danach'),outside_unchanged=outside(image())==baseline,
                dragged_surface=rect_data(affected),sizes=split.sizes())
            return True
        self.wait_for(ready)

    def office_sequence(self,step):
        names=iter(step['names']);state={};measurements=[]
        def advance():
            if state.get('selecting'):
                hit, _ = self.window.selected()
                if hit is None or hit.name != state['name']:
                    waiting = self.waiting
                    self.select_names([state['name']], {})
                    state['selection_ready'] = self.waiting[0]
                    self.waiting = waiting
                    state['stable_since'] = time.monotonic()
                    return False
                if not state['selection_ready']() or self.window.preview_timer.isActive() or time.monotonic() - state['stable_since'] < .2:
                    return False
                waiting = self.waiting
                self.load_preview(step)
                state['ready'] = self.waiting[0]
                self.waiting = waiting
                state.pop('selecting')
                return False
            if 'ready' in state:
                if not state['ready']():return False
                measurements.append(dict(name=state['name'],duration_ms=round((time.monotonic()-state['started'])*1000,2),
                    office_convert=[r for r in self.diagnostic_events[state['cursor']:] if r['event']=='office_convert']))
                state.clear();state['due']=time.monotonic()+step.get('pause_ms',100)/1000
            if time.monotonic()<state.get('due',0):return False
            try:name=next(names)
            except StopIteration:self.extra['files']=measurements;return True
            waiting=self.waiting
            self.select_names([name],{})
            state['selection_ready'] = self.waiting[0]
            self.waiting = waiting
            state.update(name=name,started=time.monotonic(),cursor=len(self.diagnostic_events))
            state.update(selecting=True, stable_since=time.monotonic())
            return False
        self.wait_for(advance,step.get('timeout_s',120))


SUCHWOERTER_STEPS = {'search_words_replace': 'replace_step', 'search_words_meant': 'meant_step',
                     'search_words_menu': 'menu_step', 'did_you_mean': 'meant_notice_step',
                     'spellcheck_setup': 'setup_hint_step', 'search_filter_chips': 'chips_step',
                     'search_button_load_more': 'paging_step', 'saved_search_text': 'remembered_text_step',
                     'terms_window': 'terms_window_step'}
SCHREIBWEISEN_STEPS = {'repetition_1600': 'repeat_step', 'spellings_variants': 'variants_step',
                       'spellings': 'spellings_step', 'real_spellings': 'real_step'}
SCHREIBWEISEN_INHALT_STEPS = {'spellings_content_variants': 'variants_step',
                              'spellings_content_acceptance': 'accept_step', 'spellings_content': 'content_step',
                              'real_spellings_content': 'real_step'}
LADEN_STEPS = {'loading': 'load_step', 'real_loading': 'real_step'}
WIE_GETIPPT_STEPS = {'as_typed_offer': 'offer_step', 'as_typed_protection': 'protect_step',
                     'real_as_typed': 'real_step', 'operator_undo': 'operator_undo_step'}
