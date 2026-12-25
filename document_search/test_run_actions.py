"""Read-only acceptance actions using production controls and measured events."""
from .test_run_wait import wait_ms  # instead of QTest.qWait
from .ui.latency import test_run_work
from contextlib import nullcontext
from importlib import import_module
import time
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPainter
from PySide6.QtTest import QTest
from .errors import ConfigurationError
from .test_run_kit_surface import KitSurfaceSteps
from .test_run_widgets import rect_data

# Action -> (module, function, arguments). The function returns the measured values or adds them itself; the module is
# imported only when the step runs. ``quiet`` marks steps whose pauses belong to the test run, not to the app.
STEPS = {
    'result_filters_5000': ('test_run_0421', 'result_filter_step', 'runner'),
    'manual': ('test_run_0421', 'handbook_step', 'runner'),
    'ocr_reaction': ('test_run_0421', 'overlay_step', 'runner'),
    'spelling_correction': ('test_run_0430', 'spelling_step', 'runner'),
    'openthesaurus_synonyms': ('test_run_0430', 'open_thesaurus_step', 'runner'),
    'results_load_more_3000': ('test_run_0430', 'append_results_step', 'runner step'),
    'dictionary_programs': ('test_run_0430', 'dictionary_programs_step', 'runner'),
    'ocr_automatic': ('test_run_0430', 'ocr_policy_step', 'runner'),
    'ocr_char_mapping': ('test_run_0430', 'repair_step', 'runner'),
    'libreoffice_thesauri': ('test_run_0430', 'thesauri_step', 'runner'),
    'dictionary_suggestions': ('test_run_0430', 'vocabulary_step', 'runner'),
    'wikdict_read_again': ('test_run_0430_evening', 'wikdict_reimport_step', ''),
    'type_in_search_field': ('test_run_0430_evening', 'typing_step', 'runner'),
    'sense_groups': ('test_run_0430_evening', 'meaning_step', 'runner'),
    'accounts_inventory': ('test_run_0440', 'account_data_step', ''),
    'accounts_sessions': ('test_run_0440', 'account_sessions_step', ''),
    'accounts_bindings': ('test_run_0440', 'account_bindings_step', 'quiet'),
    'accounts_open_routes': ('test_run_0440', 'account_routes_step', ''),
    'accounts_browser_profiles': ('test_run_0440', 'account_browser_step', ''),
    'accounts_switch': ('test_run_0440', 'account_switch_step', 'runner'),
    'accounts_reports': ('test_run_0440', 'account_report_step', ''),
    'protocol_change_lock': ('test_run_0440', 'diagnostic_rollover_step', ''),
    'manage_nas': ('test_run_0441', 'nas_management_step', ''),
    'spellcheck_settings': ('test_run_0441', 'spelling_settings_step', ''),
    'spelling_note': ('test_run_0441', 'spelling_notice_step', ''),
    'result_filters_sidebar': ('test_run_0441', 'result_filter_sidebar_step', 'quiet'),
    'accounts_view': ('test_run_0441', 'account_layout_step', 'runner'),
    'setup_overview': ('test_run_0441', 'setup_overview_step', 'runner'),
    'add_account': ('test_run_0441', 'add_account_step', 'runner'),
    'accounts_start': ('test_run_0441', 'startup_accounts_step', ''),
    'previews_filtered': ('test_run_0441', 'filtered_preview_batch_step', 'runner'),
    'accounts_storage_locations': ('test_run_0441', 'storage_accounts_step', ''),
    'nas_connection': ('test_run_0441', 'nas_settings_step', ''),
    'language_menu': ('test_run_44_43_a', 'language_menu_step', 'runner'),
    'language_check': ('test_run_44_43_a', 'window_step', 'runner step'),
    'text_comparison': ('test_run_44_43_a', 'window_step', 'runner step'),
    'language_restart': ('test_run_44_43_a', 'restart_step', 'runner step'),
    'b_terms_groups': ('test_run_44_b', 'run_step', 'runner action step'),
    'b_terms_real': ('test_run_44_b', 'run_step', 'runner action step'),
    'k_cancellation_empty': ('test_run_44_k', 'run_step', 'runner action'),
    'k_third_click': ('test_run_44_k', 'run_step', 'runner action'),
    'k_notice_mapping': ('test_run_44_k', 'run_step', 'runner action'),
    'k_empty_section': ('test_run_44_k', 'run_step', 'runner action'),
    'operators_function': ('test_run_44_o1', 'action', 'runner step'),
    'real_operators_function': ('test_run_44_o1', 'action', 'runner step'),
    'operators_help': ('test_run_44_o2', 'action', 'runner step'),
    'operators_argument': ('test_run_44_o2', 'action', 'runner step'),
    'operators_error': ('test_run_44_o2', 'action', 'runner step'),
    'operators_formula': ('test_run_44_o2', 'action', 'runner step'),
    'operators_wrap': ('test_run_44_o2', 'action', 'runner step'),
    'operators_pair': ('test_run_44_o2', 'action', 'runner step'),
    'operators_wildcard': ('test_run_44_o2', 'action', 'runner step'),
    'operators_terms': ('test_run_44_o3', 'action', 'runner step'),
    'operators_terms_menu': ('test_run_44_o3', 'action', 'runner step'),
    'real_operators_terms': ('test_run_44_o3', 'action', 'runner step'),
    'operators_name_list': ('test_run_44_v', 'action', 'runner step'),
    'operators_context_menu': ('test_run_44_v', 'action', 'runner step'),
    'operators_scope': ('test_run_44_v', 'action', 'runner step'),
    'terms_filter': ('test_run_44_v', 'action', 'runner step'),
    'share_diagnosis': ('test_run_45_p', 'share_diagnosis_step', 'runner'),
    'photos_sidebar': ('test_run_addendum_l', 'photo_sidebar_step', ''),
    'network_share_account': ('test_run_addendum_l', 'share_account_step', ''),
    'search_words': ('test_run_addendum_l', 'search_words_step', ''),
    'storage_locations_account_switch': ('test_run_addendum_l', 'storage_switch_step', ''),
    'storage_locations_page': ('test_run_addendum_l', 'storage_page_step', ''),
    'storage_location_dialog': ('test_run_addendum_l', 'mapping_dialog_step', ''),
    'network_shares_tool': ('test_run_addendum_l', 'shares_tool_step', ''),
    'photos_accounts': ('test_run_addendum_l', 'photos_accounts_step', ''),
    'smb_owner': ('test_run_addendum_l', 'smb_owner_step', ''),
    'separate_mapping': ('test_run_addendum_l', 'mapping_disconnect_step', ''),
    'spellcheck_start': ('test_run_addendum_l', 'spelling_start_step', ''),
    'photos_two_searches': ('test_run_addendum_n', 'photos_two_searches_step', 'runner'),
    'universal_outage': ('test_run_addendum_n', 'universal_failure_step', 'runner'),
    'smb_deviations': ('test_run_addendum_n', 'smb_deviations_step', ''),
    'search_words_limited': ('test_run_addendum_p', 'search_words_limits_step', ''),
    'map_result_filters': ('test_run_addendum_p', 'map_filters_step', 'runner'),
    'search_button_width': ('test_run_addendum_p', 'search_button_width_step', ''),
    'suggestion_list_correction': ('test_run_addendum_p', 'typing_list_correction_step', 'runner'),
    'terms_unchanged': ('test_run_addendum_p', 'terms_unchanged_step', 'runner'),
    'network_shares_accounts': ('test_run_addendum_p', 'network_shares_accounts_step', ''),
    'connect_without_password': ('test_run_addendum_p', 'connect_without_password_step', ''),
    'as_typed_offer': ('test_run_as_typed', 'offer_step', 'runner step'),
    'as_typed_protection': ('test_run_as_typed', 'protect_step', 'runner step'),
    'real_as_typed': ('test_run_as_typed', 'real_step', 'runner step'),
    'operator_undo': ('test_run_as_typed', 'operator_undo_step', 'runner step'),
    'close_subprocess': ('test_run_closing', 'subprocess_close_step', 'runner step'),
    'spellings_content_variants': ('test_run_content_spellings', 'variants_step', 'runner step'),
    'spellings_content_acceptance': ('test_run_content_spellings', 'accept_step', 'runner step'),
    'spellings_content': ('test_run_content_spellings', 'content_step', 'runner step'),
    'real_spellings_content': ('test_run_content_spellings', 'real_step', 'runner step'),
    'loading': ('test_run_loading', 'load_step', 'runner step'),
    'real_loading': ('test_run_loading', 'real_step', 'runner step'),
    'map_start': ('test_run_map_start', 'map_start_step', 'runner'),
    'map_during_search': ('test_run_map_start', 'map_during_search_step', 'runner'),
    'match': ('test_run_match', 'fixture_step', 'runner step'),
    'real_match': ('test_run_match', 'real_step', 'runner step'),
    'map_tiles': ('test_run_photo_map', 'tiles_step', ''),
    'map_view': ('test_run_photo_map', 'map_step', 'runner'),
    'map_detach_while_loading': ('test_run_photo_map', 'map_detach_loading_step', 'runner'),
    'photos_error_cases': ('test_run_photos', 'photo_failure_step', ''),
    'photos_rating': ('test_run_photos', 'photo_rating_step', ''),
    'photos_directory': ('test_run_photos', 'photo_inventory_step', ''),
    'photos_albums': ('test_run_photos', 'photo_album_step', ''),
    'photos_diff': ('test_run_photos', 'photo_diff_step', ''),
    'photos_thumbnail': ('test_run_photos', 'photo_thumbnail_step', ''),
    'photos_rights': ('test_run_photos', 'photo_permissions_step', ''),
    'photos_parallel': ('test_run_photos', 'photo_parallel_step', 'runner'),
    'photos_file_pair': ('test_run_photos', 'photo_pair_step', ''),
    'real_search_words': ('test_run_real_way', 'search_words_step', 'runner step'),
    'real_network': ('test_run_real_way', 'network_step', 'runner step'),
    'spellcheck_languages': ('test_run_real_way', 'spelling_languages_step', 'runner step'),
    'real_map': ('test_run_real_way', 'map_step', 'runner step'),
    'word_line_empty': ('test_run_round_0460g', 'word_line_empty_step', 'runner'),
    'history_while_typing': ('test_run_round_0460g', 'history_typing_step', 'runner'),
    'word_menu_before_search': ('test_run_round_0460g', 'word_menu_before_search_step', 'runner'),
    'network_restart': ('test_run_round_0460g', 'network_restart_step', 'runner'),
    'storage_locations_sign_ins': ('test_run_round_0460g', 'storage_logins_step', 'runner'),
    'network_program_start': ('test_run_round_0460g', 'autoconnect_step', 'runner'),
    'search_button_running_search': ('test_run_round_0460g', 'search_button_running_step', 'runner'),
    'search_words_replace': ('test_run_search_words', 'replace_step', 'runner step'),
    'search_words_meant': ('test_run_search_words', 'meant_step', 'runner step'),
    'search_words_menu': ('test_run_search_words', 'menu_step', 'runner step'),
    'did_you_mean': ('test_run_search_words', 'meant_notice_step', 'runner step'),
    'spellcheck_setup': ('test_run_search_words', 'setup_hint_step', 'runner step'),
    'search_filter_chips': ('test_run_search_words', 'chips_step', 'runner step'),
    'search_button_load_more': ('test_run_search_words', 'paging_step', 'runner step'),
    'saved_search_text': ('test_run_search_words', 'remembered_text_step', 'runner step'),
    'terms_window': ('test_run_search_words', 'terms_window_step', 'runner step'),
    'spellcheck_build': ('test_run_spellcheck', 'setup_step', 'runner step'),
    'spellcheck_cases': ('test_run_spellcheck', 'cases_step', 'runner step'),
    'repetition_1600': ('test_run_spellings', 'repeat_step', 'runner step'),
    'spellings_variants': ('test_run_spellings', 'variants_step', 'runner step'),
    'spellings': ('test_run_spellings', 'spellings_step', 'runner step'),
    'real_spellings': ('test_run_spellings', 'real_step', 'runner step'),
    'splash': ('test_run_splash', 'splash_step', 'runner step'),
    'real_start': ('test_run_splash', 'real_start_step', 'runner step'),
    'stall_kind': ('test_run_stalls', 'stall_kind_step', 'runner step'),
    'real_stall': ('test_run_stalls', 'real_stall_step', 'runner step'),
    'sort_load': ('test_run_stalls', 'sort_load_step', 'runner step'),
    'tls_context': ('test_run_stalls', 'tls_context_step', 'runner step'),
    'network_location': ('test_run_stalls', 'network_location_step', 'runner step'),
    'start_input': ('test_run_startup', 'check_startup_typing', 'runner'),
    'terms_real': ('test_run_vocabulary', 'installed_vocabulary_step', 'runner'),
}
# Steps that are methods of the runner.
OWN_STEPS = {
    'settings_height': 'settings_height_step',
    'suggestions_all_corrections': 'suggestion_rows_step',
    'map_album': 'map_album_step',
    'accounts_search': 'accounts_search_step',
    'photos_mapping': 'photos_mapping_step',
    'photos_file_information': 'photos_details_step',
    'photos_search': 'photos_search_step',
    'word_forms_without_dictionary': 'word_forms_step',
    'search_help': 'search_help_step',
    'preview_layout': 'preview_layout_step',
    'end': 'end_step',
    'result_filters': 'result_filter_step',
    'cancel_search': 'cancel_search_step',
    'dialog': 'dialog_step',
    'drag_divider': 'drag_step',
    'office_sequence': 'office_sequence',
}


def step_function(action):
    """The function of an action of ``STEPS``."""
    module, function, _ = STEPS[action]
    return getattr(import_module('.' + module, __package__), function)


class InspectionActions(KitSurfaceSteps):
    def inspection_action(self, step):
        """Run a step of ``STEPS`` or ``OWN_STEPS``; False for every other action."""
        action = step['action']
        if action in OWN_STEPS:
            getattr(self, OWN_STEPS[action])(step)
            return True
        if action not in STEPS:
            return False
        arguments = STEPS[action][2].split()
        values = [dict(runner=self, step=step, action=action)[name] for name in arguments if name != 'quiet']
        with test_run_work() if 'quiet' in arguments else nullcontext():
            result = step_function(action)(*values)
        if isinstance(result, dict):
            self.extra.update(result)
        return True

    def settings_height_step(self, step):
        from .test_run_0421 import settings_height_step
        settings_height_step(self, step['page'])

    def suggestion_rows_step(self, step):
        from .test_run_addendum_l import suggestion_rows_step
        self.extra.update(suggestion_rows_step(self.window))

    def map_album_step(self, step):
        from .test_run_photo_map import live_map_step
        live_map_step(self, step.get('album', ''))

    def accounts_search_step(self, step):
        """Staged search over several accounts, then the real one."""
        from .test_run_0440 import account_live_search_step, account_search_step
        with test_run_work():
            self.extra['synthetic'] = account_search_step()
            account_live_search_step(self, step.get('search_text', ''))

    def photos_mapping_step(self, step):
        """Staged mapping of Photos paths, then the real one."""
        from .test_run_photos import photo_live_mapping_step, photo_mapping_step
        self.extra['synthetic'] = photo_mapping_step()
        photo_live_mapping_step(self, step.get('file_path', ''))

    def photos_details_step(self, step):
        """Staged file information of Photos, then the real one."""
        from .test_run_photos import photo_details_step, photo_live_details_step
        self.extra['synthetic'] = photo_details_step()
        photo_live_details_step(self, step.get('file_path', ''))

    def photos_search_step(self, step):
        """Staged search in Photos, then the real one."""
        from .test_run_photos import photo_live_search_step, photo_search_step
        self.extra['synthetic'] = photo_search_step()
        photo_live_search_step(self, step.get('tag', ''))

    def word_forms_step(self, step):
        """Plural forms by the rules alone."""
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

    def search_help_step(self, step):
        """Open or close the search help."""
        w = self.window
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

    def preview_layout_step(self, step):
        """Position, width and arrangement of the preview; everything is restored."""
        w = self.window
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

    def end_step(self, step):
        """Close the window and wait until it is gone."""
        self.reset_test_filters()
        self.extra['close_step']=[];self.extra['close_timeout']=[]
        self.close_requested_by_runner = True
        self.window.close()
        def ready():
            if self.extra['close_timeout']:raise TimeoutError('close_timeout')
            return any(r.get('step')=='destroy_window' for r in self.extra['close_step'])
        self.wait_for(ready,8)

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
