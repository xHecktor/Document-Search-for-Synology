"""Strict, side-effect-free validation of extended acceptance steps."""
import re
from .errors import ConfigurationError
from .test_run_44_o1 import KEYS as OPERATOR_KEYS
from .test_run_44_o2 import KEYS as OPERATOR_HELP_KEYS
from .test_run_44_o3 import KEYS as OPERATOR_TERM_KEYS
from .test_run_44_v import KEYS as REWORK_44_KEYS

VIEWS = {'details':'compact', 'matches':'snippets',
         'tiles_medium':'tiles_medium', 'tiles_large':'tiles_large', 'map':'map'}
SORT_COLUMNS = {'name': 0, 'date': 4, 'size': 3, 'type': 1, 'relevance': 5, 'none': -1}
ACTIONS = {'open':'Öffnen', 'download':'Herunterladen',
           'show_in_folder':'Im Ordner zeigen', 'in_file_station':'In File Station zeigen',
           'in_drive':'In Synology Drive öffnen', 'show_in_browser':'Im Browser anzeigen',
           'preview_loading':'Vorschau laden', 'double_click':None}
SURFACES={'main_window','result_status','settings','my_searches','search_conditions','check_windows','setup_guide','search_help','result_filters','availability','file_information','divider','storage_locations','storage_location','network_shares','diagnosis',
          'pdf_check','storage_checks','search_header','recycle_bin','storage_log'}
EXTRA_KEYS = {
    'language_check': {'window'},
    'text_comparison': {'window'},
    'language_restart': {'language'},
    'language_menu': set(),
    **OPERATOR_KEYS,
    **OPERATOR_HELP_KEYS,
    **OPERATOR_TERM_KEYS,
    **REWORK_44_KEYS,
    'settings_height': {'page'},
    'result_filters_5000': set(),
    'results_load_more_3000': {'search_bar_measured_again_max', 'result_filters_rebuilt_max',
                              'no_python_stall_over_ms', 'no_qt_stall_over_ms'},
    'openthesaurus_synonyms': set(),
    'spelling_correction': set(),
    'type_in_search_field': set(),
    'start_input': set(),
    'accounts_inventory': set(),
    'accounts_sessions': set(),
    'accounts_bindings': set(),
    'accounts_open_routes': set(),
    'accounts_browser_profiles': set(),
    'accounts_switch': set(),
    'accounts_search': {'search_text'},
    'accounts_reports': set(),
    'photos_mapping': {'file_path'},
    'photos_file_information': {'file_path'},
    'photos_search': {'tag'},
    'photos_file_pair': set(),
    'photos_parallel': set(),
    'photos_rights': set(),
    'photos_thumbnail': set(),
    'photos_diff': set(),
    'photos_albums': set(),
    'photos_directory': set(),
    'photos_rating': set(),
    'protocol_change_lock': set(),
    'wikdict_read_again': set(),
    'terms_real': set(),
    'nas_connection': set(),
    'accounts_storage_locations': set(),
    'previews_filtered': set(),
    'accounts_start': set(),
    'add_account': set(),
    'setup_overview': set(),
    'accounts_view': set(),
    'result_filters_sidebar': set(),
    'spelling_note': set(),
    'spellcheck_settings': set(),
    'manage_nas': set(),
    'map_tiles': set(),
    'map_view': set(),
    'map_detach_while_loading': set(),
    'map_album': {'album'},
    # Plan 0460, the real way of a user (read-only, the user's real data).
    'real_network': {'window'},
    'real_search_words': {'word', 'similar', 'way', 'time_rule'},
    'real_map': {'search'},
    # Classify stalls, plan 0500a.
    'stall_kind': {'case', 'duration_ms', 'kind', 'holder_in_report', 'qt_event', 'frames_contains'},
    'real_stall': {'type', 'all_pages', 'sort', 'report_stalls_by_kind',
                    'no_python_stall_over_ms', 'no_import_stall',
                    'search_bar_measured_again_max', 'no_qt_stall_at'},
    'close_subprocess': {'case', 'view', 'close_after_map_start_ms',
                                'process_ends_max_ms', 'block_s',
                                'process_ends_max_s', 'close_stall_file', 'stack_contains_function'},
    'sort_load': {'rows', 'columns', 'max_ms'},
    'paint': {'results', 'window', 'view', 'pictures', 'median_max_ms',
                 'max_ms', 'scroll', 'measuring_wrapper_outside_test_run'},
    'tls_context': {'requests', 'contexts_max'},
    'network_location': {'case', 'measurements_ms', 'builds_per_measurement', 'requests_run', 'expected',
                 'interfaces_duration_ms', 'no_stall_over_ms', 'change_recognized'},
    # A deselected language (only in memory) is not checked.
    'spellcheck_languages': {'deselected', 'word'},
    # Building the word lists, and fixed cases through the real way (plan 0470).
    'spellcheck_build': {'wait_s'},
    # Use of the search words (plan 0480, generated dictionary).
    'search_words_replace': {'type', 'expected_field', 'unclear', 'replaced', 'back', 'cursor_stays',
                             'cursor_in_word_unchanged', 'focus_lost_replaced', 'enter_at_once',
                             'enter_waits_max_ms', 'after_back_wavy'},
    'search_words_meant': {'type', 'word', 'choose', 'expected_field', 'similar_to',
                            'previous_ticks_dropped', 'marking', 'no_repeated_replacing'},
    'search_words_menu': {'type', 'word', 'only_first_meaning', 'more_opens_window', 'plus_counts',
                          'first_open_max_ms', 'median_max_ms'},
    'did_you_mean': {'search', 'case', 'no_notice', 'button', 'button_highlighted', 'picture_before_click',
                    'after_as_typed', 'after_remembered', 'choose', 'line_wavy', 'did_you_mean'},
    # "Use as typed" (plan 0481; echt_* with probes to the NAS).
    'as_typed_offer': {'case', 'without_probes', 'type', 'delivers', 'does_not_deliver', 'expected_text', 'probes', 'probes_size',
                            'own_query_id', 'start_after_first_page', 'picture', 'no_banner', 'line_kind',
                            'line_tooltip', 'field_unchanged', 'menu_sentence', 'menu_notes', 'menu_action',
                            'not_in_did_you_mean', 'expected_field', 'marking', 'own_word', 'searched_again',
                            'offer_afterwards', 'type_again', 'replaced_again', 'wavy_again', 'way', 'offer',
                            'include_off', 'place', 'button', 'button_highlighted', 'sentence', 'choose', 'probe_raises',
                            'message', 'probe_duration_ms', 'type_meanwhile', 'discarded', 'result_filters_empty',
                            'only_result_filters_message', 'afterwards', 'more_probes'},
    'as_typed_protection': {'way', 'type', 'restart', 'replaced', 'wavy'},
    'real_as_typed': {'word', 'correction_simulated', 'offer', 'error_1600', 'main_search_unchanged',
                         'offer_max_ms'},
    # Ctrl+Z and Ctrl+Y after the commands in the menu of the search field.
    'operator_undo': {'text', 'word', 'commands', 'ctrl_z_one_step', 'ctrl_y'},
    # Spellings in filenames (plan 0490).
    'repetition_1600': {'case', 'serials_rise', 'query_id_equal', 'success_after_attempt'},
    'spellings_variants': {'word', 'contains', 'does_not_contain', 'search', 'words'},
    'spellings': {'case', 'type', 'normal', 'variants', 'sorting', 'section_first', 'section_title',
                      'section_number', 'line', 'result_filters', 'counting', 'picture', 'requests_size',
                      'condition_field', 'search_word_of_variant_search', 'own_query_id', 'start_after_first_page',
                      'per_account', 'already_normal', 'variants_duration_ms', 'result_filters_meanwhile',
                      'footer_meanwhile', 'selection_stays', 'notice', 'did_you_mean', 'empty_state', 'tick',
                      'empty_title_meanwhile', 'empty_text_meanwhile', 'did_you_mean_meanwhile', 'empty_text',
                      'shown', 'tick_afterwards', 'shown_afterwards', 'sections', 'back_relevance',
                      'result_filters_section', 'section', 'setting', 'requests_variants', 'line_without',
                      'search_scope', 'type_meanwhile', 'discarded', 'afterwards', 'more_variant_searches',
                      'counting_with_field_raises', 'counting_normal', 'variant_search_raises', 'message'},
    'real_spellings': {'type', 'file', 'normal', 'notice', 'error_1600', 'max_ms_after_first_page',
                           'picture', 'sorting', 'counting_with_field', 'main_search_unchanged',
                           'room_wait_page_max_ms'},
    # Spellings in the content (plan 0520).
    'spellings_content_variants': {'word', 'contains', 'does_not_contain', 'base_forms', 'without_dictionary',
                                       'search', 'words'},
    'spellings_content_acceptance': {'word', 'match', 'accepted', 'kind'},
    'spellings_content': {
        'case', 'type', 'normal', 'content', 'filename', 'sorting', 'section_title', 'section_number',
        'section_number_text', 'line', 'section_title_result_filters', 'result_filters', 'counting', 'picture',
        'requests_size', 'mode', 'own_query_id', 'start_after_first_page', 'after_spellings_filename',
        'per_account', 'requests_per_word', 'in_second_request', 'second_request_contains', 'b_results',
        'requests_a_min', 'chars_per_request_max', 'already_normal', 'already_by_name',
        'content_results', 'content_accepted', 'footer_min', 'content_duration_ms',
        'result_filters_meanwhile', 'selection_stays', 'notice', 'did_you_mean', 'empty_state',
        'empty_text_meanwhile', 'did_you_mean_meanwhile', 'sublines', 'tick', 'shown',
        'tick_afterwards', 'shown_afterwards', 'choose', 'match_marked', 'sentence', 'sections',
        'back_relevance', 'result_filters_section', 'section', 'setting', 'requests_content', 'search_scope',
        'type_meanwhile', 'discarded', 'afterwards', 'more_requests_content', 'after_ms', 'new_search',
        'sent_after_new_search', 'indicate_with_field', 'event', 'kinds', 'without_search_words', 'doc_id',
        'sent_as_number', 'content_without_snippet', 'match_delivers', 'accepted', 'fetches_max',
        'with_orig_keyword', 'without_orig_keyword', 'content_search_raises', 'message', 'no_stall_over_ms',
        'acceptance_in_worker'},
    'real_spellings_content': {'type', 'files', 'normal', 'notice', 'error_1600',
                                  'max_ms_after_first_page', 'picture', 'sorting', 'main_search_unchanged',
                                  'room_wait_page_max_ms', 'no_stall_over_ms', 'report_duration'},
    # Terms window from "More terms and meanings …" keeps the word.
    'terms_window': {'word', 'other_edited', 'stays_chosen'},
    'spellcheck_setup': {'type'},
    'search_filter_chips': {'filter', 'width'},
    'search_button_load_more': {'count_text_during'},
    'saved_search_text': {'type'},
    'spellcheck_cases': {'sentence', 'min', 'wrongly_replaced', 'wrongly_replaced_max',
                               'marked_max', 'main_language'},
    # Search line, word menu, typing list, network sign-ins and search button.
    'word_line_empty': set(),
    'history_while_typing': set(),
    'word_menu_before_search': set(),
    'network_restart': set(),
    'storage_locations_sign_ins': set(),
    'network_program_start': set(),
    'search_button_running_search': set(),
    'map_start': set(),
    'map_during_search': set(),
    'spellcheck_start': set(),
    'photos_sidebar': set(),
    'separate_mapping': set(),
    'smb_owner': set(),
    'photos_accounts': set(),
    'photos_two_searches': set(),
    'k_cancellation_empty': set(),  # Canceled search, sorting, assignment hint and empty sections.
    'k_third_click': set(),
    'k_notice_mapping': set(),
    'k_empty_section': set(),
    'b_terms_groups': set(),  # Window "Manage similar terms".
    'b_terms_real': {'word', 'stall_max_ms'},
    'universal_outage': set(),
    'smb_deviations': set(),
    'network_shares_accounts': set(),
    'terms_unchanged': set(),
    'share_diagnosis': set(),
    'suggestion_list_correction': set(),
    'search_words_limited': set(),
    'map_result_filters': set(),
    'search_button_width': set(),
    'connect_without_password': set(),
    'network_shares_tool': set(),
    'storage_location_dialog': set(),
    'storage_locations_page': set(),
    'storage_locations_account_switch': set(),
    'network_share_account': set(),
    'suggestions_all_corrections': set(),
    'search_words': set(),
    'photos_error_cases': set(),
    'sense_groups': set(),
    'dictionary_programs': set(),
    'manual': set(),
    'ocr_reaction': set(),
    'word_forms_without_dictionary': set(),
    'ocr_automatic': set(),
    'ocr_char_mapping': set(),
    'libreoffice_thesauri': set(),
    'dictionary_suggestions': set(),
    'rework_36': {'case'},
    'rework_37_38': {'case'},
    'rework_41': {'case'},
    'result_filters': {'section','values','chips_empty','reset','enter_extension'},
    'search_help': {'state'},
    'dialog': {'name','nas_folder','timeout_s'},
    'drag_divider': {'divider','pixel','steps','pause_ms'},
    'preview_layout': {'value','tab','information','width'},
    'office_sequence': {'names','pause_ms','timeout_s'},
    'end': set(),
    'cancel_search': {'timeout_s'},
    'section': {'source','state'},
    'sort': {'column','descending'},
    'check_log': {'events','max','reset','first_picture_ms','from_ms'},
    'window_size': {'window','page','widths','heights','maximized','timeout_s'},
    'interface': {'check_write_permission','max_ms','folder_clicks','step','area','page','tab','name','values','remove','nas_folder','timeout_s','access_kind','cancellation','preview','shortened','await_preparation','menu_view','placement_form','marking_header','unreadable_text'},
    'mark_several': {'names','source','results'}, 'context_menu': {'expected'},
    'action': {'name','key','run','timeout_s','results','expected_way'},
    'filter_selection': {'search_text','choose'}, 'all_filters': set(),
    'view': {'value'}, 'scroll': {'direction','pages','wait_ms'},
    'pdf_search': {'word','forward','back','timeout_s'},
    'match': {
        'case', 'pdf_text', 'file', 'search_word', 'found_as', 'kind', 'nas_snippets', 'nas_snippet_chars',
        'preview_search_text', 'counter', 'counter_equal', 'jump_to_place', 'source_before', 'source_after',
        'switch_nas_document', 'area_visible_throughout', 'found_as_text', 'rows_max',
        'no_stall_over_ms', 'notice', 'clicks', 'loading_delayed_ms', 'clicks_while_loading',
        'own_term', 'header_text', 'collapse', 'results_switch', 'collapsed_after_switch',
        'counter_in_header', 'collapsed_after_restart', 'files', 'switch', 'visibility_changes_max',
        'area_visible', 'scroll_bar', 'place_in_snippet_visible',
        'area_place', 'above_file_information', 'file_information_off',
        'place_centered_deviation_rows_max', 'current_place_highlighted',
    },
    'real_match': {
        'search_word', 'folder_like_plan', 'file', 'counter_min', 'source_after',
        'switch_nas_document_max', 'no_stall_over_ms',
    },
    'columns': set(), 'window': set(), 'desktop_screenshot': {'name','foreground','focus','timeout_s'},
    'downloads': {'operation','confirmed'},
}


def _language(step, require, text):
    action = step['action']
    from .test_run_44_43_a import PREFERENCES, WINDOWS

    if action == 'language_restart':
        require(step.get('language', 'en') in PREFERENCES, 'language_restart needs auto, en or de.')
    else:
        require(step.get('window') in WINDOWS, f'{action} needs one of these windows: {", ".join(WINDOWS)}.')


def _operator(step, require, text):
    from .test_run_44_o1 import validate as validate_operator_step
    validate_operator_step(step, require)


def _operator_help(step, require, text):
    from .test_run_44_o2 import validate as validate_operator_help_step
    validate_operator_help_step(step, require)


def _operator_terms(step, require, text):
    from .test_run_44_o3 import validate as validate_operator_term_step
    validate_operator_term_step(step, require)


def _rework_44(step, require, text):
    from .test_run_44_v import validate as validate_rework_44_step
    validate_rework_44_step(step, require)


def _b_terms_real(step, require, text):
    if 'stall_max_ms' in step:
        require(type(step['stall_max_ms']) is int and step['stall_max_ms'] >= 1,
                'stall_max_ms needs a positive whole number (ms).')


def _results_load_more_3000(step, require, text):
    for key in ('search_bar_measured_again_max', 'result_filters_rebuilt_max',
                'no_python_stall_over_ms', 'no_qt_stall_over_ms'):
        if key in step:
            require(type(step[key]) is int and step[key] >= (1 if key.endswith('_ms') else 0),
                    f'{key} needs a valid whole number.')


def _paint(step, require, text):
    rows, size, mode = (step.get(key) for key in ('results', 'window', 'view'))
    require(type(rows) is int and 1 <= rows <= 30_000, 'paint: results between 1 and 30000.')
    require(isinstance(size, list) and len(size) == 2
            and all(type(value) is int and 1 <= value <= 4096 for value in size),
            'paint: window needs a width and height up to 4096 pixels.')
    require(mode in ('snippets', 'compact'), 'paint: view is snippets or compact.')
    if 'measuring_wrapper_outside_test_run' in step:
        require(type(step['measuring_wrapper_outside_test_run']) is bool,
                'paint: measuring_wrapper_outside_test_run is true or false.')
        require(not (step.keys() & {'pictures', 'median_max_ms', 'max_ms', 'scroll'}),
                'paint: check drawing times and the measuring shell in separate steps.')
    frames = step.get('pictures', 40)
    require(type(frames) is int and 1 <= frames <= 200, 'paint: pictures between 1 and 200.')
    require(type(step.get('scroll', False)) is bool, 'paint: scroll is true or false.')
    for key in ('median_max_ms', 'max_ms'):
        if key in step:
            require(type(step[key]) in (int, float) and 0 < step[key] <= 10_000,
                    f'paint: {key} needs a positive duration.')


def _sort_load(step, require, text):
    rows, columns, limit = (step.get(key) for key in ('rows', 'columns', 'max_ms'))
    require(type(rows) is int and 2 <= rows <= 30_000, 'sort_load: rows between 2 and 30000.')
    require(isinstance(columns, list) and 1 <= len(columns) <= 4
            and all(column in ('date', 'name', 'size', 'relevance') for column in columns),
            'sort_load: columns contains date, name, size or relevance.')
    require(type(limit) is int and limit > 0, 'sort_load: max_ms must be positive.')


def _tls_context(step, require, text):
    requests, limit = step.get('requests'), step.get('contexts_max')
    require(type(requests) is int and 1 <= requests <= 1000, 'tls_context: requests between 1 and 1000.')
    require(type(limit) is int and 1 <= limit <= requests, 'tls_context: invalid context limit.')


def _network_location(step, require, text):
    case = step.get('case')
    require(case in ('under_load', 'without_load', 'without_load_confirmation', 'interfaces_slow'),
            'network_location: unknown case.')
    if case == 'interfaces_slow':
        for key, maximum in (('interfaces_duration_ms', 5000), ('no_stall_over_ms', 2000)):
            require(type(step.get(key)) is int and 0 < step[key] <= maximum,
                    f'network_location: invalid value for {key}.')
        require(type(step.get('change_recognized')) is bool, 'network_location: change_recognized is true or false.')
        require(not (step.keys() & {'measurements_ms', 'builds_per_measurement', 'requests_run', 'expected'}),
                'network_location: connection values apply only to TCP measurements.')
    else:
        measurements, connections = step.get('measurements_ms'), step.get('builds_per_measurement')
        require(isinstance(measurements, list) and 1 <= len(measurements) <= 100
                and all(type(value) in (int, float) and 0 <= value <= 2000 for value in measurements),
                'network_location: measurements_ms needs consecutive latencies.')
        require(type(connections) is int and 1 <= connections <= 100,
                'network_location: builds_per_measurement must be a positive whole number.')
        require(step.get('requests_run') is (case == 'under_load')
                and step.get('expected') in ('home_network', 'external'), 'network_location: invalid connection case.')
        require(not (step.keys() & {'interfaces_duration_ms', 'no_stall_over_ms', 'change_recognized'}),
                'network_location: interface values apply only to interfaces_slow.')


def _rework(step, require, text):
    action = step['action']
    from .test_run_rework import CASES, FILE_CASES, FOLLOWUP_CASES
    cases = {'rework_36': CASES, 'rework_37_38': FILE_CASES, 'rework_41': FOLLOWUP_CASES}[action]
    require(isinstance(step.get('case'), str) and step['case'] in cases, 'Unknown follow-up case.')


def _settings_height(step, require, text):
    from .ui.settings_pages import PAGE_KEYS
    page = step.get('page')
    require(isinstance(page, str) and page in PAGE_KEYS, 'Unknown settings page.')


def _real_network(step, require, text):
    require(step.get('window') in ('network_shares', 'add_storage_location'),
            'real_network needs window network_shares or add_storage_location.')


def _real_search_words(step, require, text):
    text('word')
    require(type(step.get('similar')) is bool, 'real_search_words needs similar (true/false).')
    require(step.get('way') in ('search_button', 'suggestion_list_enter', 'enter_before_sign_in'),
            'real_search_words needs way search_button, suggestion_list_enter or enter_before_sign_in.')
    # Time rule and the demand for "suggestion" can be switched off (plan 0460).
    require(type(step.get('time_rule', True)) is bool, 'real_search_words: time_rule is true or false.')


def _real_map(step, require, text):
    text('search')


def _stall_kind(step, require, text):
    case = step.get('case')
    require(case in ('gil', 'qt', 'python') and step.get('kind') == case,
            'stall_kind needs the same value gil, qt or python for case and art.')
    duration = step.get('duration_ms')
    require(type(duration) is int and 300 <= duration <= 2000, 'stall_kind: duration_ms between 300 and 2000.')
    for key, matching_case in (('holder_in_report', 'gil'), ('qt_event', 'qt'),
                               ('frames_contains', 'python')):
        if key in step:
            require(case == matching_case, f'stall_kind: {key} applies only to {matching_case}.')
            if key == 'qt_event':
                require(type(step[key]) is bool, 'stall_kind: qt_event is true or false.')
            else:
                text(key)


def _real_stall(step, require, text):
    text('type')
    require(len(step['type']) <= 200, 'type is too long.')
    for key in ('all_pages', 'report_stalls_by_kind'):
        require(type(step.get(key)) is bool, f'real_stall: {key} is true or false.')
    order = step.get('sort')
    require(isinstance(order, list) and all(name in ('date', 'relevance') for name in order),
            'real_stall: sort is a list with date and relevance.')
    if 'no_python_stall_over_ms' in step:
        limit = step['no_python_stall_over_ms']
        require(type(limit) is int and limit > 0, 'real_stall: the stall limit must be positive.')
    if 'no_import_stall' in step:
        require(type(step['no_import_stall']) is bool, 'real_stall: no_import_stall is true or false.')
    if 'search_bar_measured_again_max' in step:
        maximum = step['search_bar_measured_again_max']
        require(type(maximum) is int and maximum >= 0, 'real_stall: the number of measurements must be at least'
                                                       ' 0.')
    if 'no_qt_stall_at' in step:
        limits = step['no_qt_stall_at']
        require(isinstance(limits, dict) and set(limits) == {'update_load_controls'}
                and type(limits['update_load_controls']) is int and limits['update_load_controls'] > 0,
                'real_stall: the Qt stall limit for update_load_controls must be positive.')


def _close_subprocess(step, require, text):
    case = step.get('case')
    require(case in ('map_loading', 'main_thread_blocked'), 'close_subprocess: unknown case.')
    map_fields = {'view', 'close_after_map_start_ms', 'process_ends_max_ms'}
    block_fields = {'block_s', 'process_ends_max_s', 'stack_contains_function'}
    map_case = case == 'map_loading'
    fields = map_fields if map_case else block_fields
    require(set(step) == fields | {'action', 'case', 'close_stall_file'}
            and step['close_stall_file'] is (not map_case),
            'close_subprocess: values for this case are missing or not allowed.')
    if map_case:
        delay, limit = step['close_after_map_start_ms'], step['process_ends_max_ms']
        require(step['view'] == 'map' and type(delay) is int and 0 <= delay <= 10_000
                and type(limit) is int and 0 < limit <= 15_000,
                'close_subprocess: map view and waiting times in milliseconds are required.')
    else:
        duration, limit = step['block_s'], step['process_ends_max_s']
        text('stack_contains_function')
        require(type(duration) is int and type(limit) is int and 0 < limit <= 30
                and limit < duration <= 120 and step['stack_contains_function'].isidentifier(),
                'close_subprocess: check blocking time, process limit and stack function.')


def _typed_text(step, require, text):
    text('type')
    require(len(step['type']) <= 200, 'type is too long.')


def _chosen_word(step, require, text):
    text('word')


def _search_words_meant(step, require, text):
    text('choose')
    text('expected_field')


def _search_words_replace(step, require, text):
    require(all(isinstance(value, str) and value in ('backspace', 'ctrl_z') for value in step.get('back', [])),
            'search_words_replace: back from backspace and ctrl_z.')
    require(isinstance(step.get('unclear', []), list) and isinstance(step.get('replaced', []), list),
            'search_words_replace: unclear and replaced are lists.')
    require(not step.get('enter_at_once') or type(step.get('enter_waits_max_ms', 400)) is int,
            'search_words_replace: enter_waits_max_ms is a whole number.')


def _search_words_menu(step, require, text):
    for key in ('first_open_max_ms', 'median_max_ms'):
        require(key not in step or (type(step[key]) is int and step[key] > 0), f'search_words_menu: {key} > 0.')


def _did_you_mean(step, require, text):
    text('search')
    require(step.get('case') in ('with_results', 'without_results', 'result_filters_priority'),
            'did_you_mean needs fall with_results, without_results or result_filters_priority.')
    require(type(step.get('no_notice', True)) is bool, 'did_you_mean: no_notice is true or false.')
    require('button' not in step or (isinstance(step['button'], str) and step['button'].strip()),
            'did_you_mean: button is a text.')
    for key in ('button_highlighted', 'picture_before_click', 'after_as_typed', 'after_remembered', 'line_wavy',
                'did_you_mean'):
        require(type(step.get(key, True)) is bool, f'did_you_mean: {key} is true or false.')
    # After "as typed" in this search or remembered permanently, only without results.
    require(not (step.get('after_as_typed') and step.get('after_remembered')),
            'did_you_mean: after_as_typed or after_remembered, not both.')
    require(not (step.get('after_as_typed') or step.get('after_remembered')) or step.get('case') == 'without_results',
            'did_you_mean: after_as_typed and after_remembered only in the case without_results.')
    require('choose' not in step or (step.get('after_as_typed') and isinstance(step['choose'], list)
                                     and len(step['choose']) == 2
                                     and all(isinstance(item, str) and item.strip() for item in step['choose'])),
            'did_you_mean: choose is [word, choice], only with after_as_typed.')
    require('did_you_mean' not in step or step.get('after_remembered'), 'did_you_mean: did_you_mean only with'
                                                                   ' after_remembered.')


def _operator_undo(step, require, text):
    text('text')
    text('word')
    require(len(step['text']) <= 200 and step['word'] in step['text'].split(),
            'operator_undo: word is a word from text.')
    require(isinstance(step.get('commands'), list) and step['commands']
            and all(item in OPERATOR_COMMANDS for item in step['commands']),
            f'operator_undo: commands from {", ".join(OPERATOR_COMMANDS)}.')
    for key in ('ctrl_z_one_step', 'ctrl_y'):
        require(type(step.get(key, True)) is bool, f'operator_undo: {key} is true or false.')


def _as_typed(step, require, text):
    validate_typed_offer(step, require, text)


def _filename_spellings(step, require, text):
    validate_spellings(step, require, text)


def _content_spellings(step, require, text):
    from .test_run_content_spellings import validate_step
    validate_step(step, require, text)


def _start_screen(step, require, text):
    validate_start_screen(step, require)


def _loading(step, require, text):
    validate_loading(step, require)


def _terms_window(step, require, text):
    text('word')
    require(isinstance(step.get('other_edited', []), list)
            and all(isinstance(value, str) and value for value in step.get('other_edited', [])),
            'terms_window: other_edited is a list of words.')
    require(type(step.get('stays_chosen', True)) is bool, 'terms_window: stays_chosen is true or false.')


def _search_button_load_more(step, require, text):
    if 'count_text_during' in step:
        text('count_text_during')


def _search_filter_chips(step, require, text):
    require(type(step.get('width')) is int and 600 <= step['width'] <= 4000, 'search_filter_chips: width 600 to 4000.')
    require(type(step.get('filter', 2)) is int and 1 <= step.get('filter', 2) <= 5, 'search_filter_chips: filter 1 to 5.')


def _spellcheck_build(step, require, text):
    if 'wait_s' in step:
        require(type(step['wait_s']) in (int, float) and 0 < step['wait_s'] <= 3600,
                'spellcheck_build: wait_s between 1 and 3600.')


def _spellcheck_cases(step, require, text):
    require(step.get('sentence') in ('fixed', 'document_words', 'correct'),
            'spellcheck_cases needs sentence fest, document_words or correct.')
    for key in ('min', 'wrongly_replaced', 'wrongly_replaced_max', 'marked_max'):
        require(key not in step or (type(step[key]) is int and step[key] >= 0),
                f'spellcheck_cases: {key} is a whole number from 0.')
    require('main_language' not in step or (isinstance(step['main_language'], str) and step['main_language'].isalpha()
                                            and 2 <= len(step['main_language']) <= 3),
            'spellcheck_cases: main_language is a language code.')


def _spellcheck_languages(step, require, text):
    code = step.get('deselected')
    require(isinstance(code, str) and code.isalpha() and 2 <= len(code) <= 3,
            'spellcheck_languages needs deselected as a language code.')
    if 'word' in step:
        text('word')


def _map_album(step, require, text):
    if 'album' in step:
        text('album')
        require(len(step['album']) <= 512, 'album is too long.')


def _accounts_search(step, require, text):
    if 'search_text' in step:
        text('search_text')
        require(len(step['search_text']) <= 1024, 'search_text is too long.')


def _photos_path(step, require, text):
    if 'file_path' in step:
        text('file_path')
        require(step['file_path'].startswith(('/photo/', '/home/Photos/')), 'file_path needs a Photos path.')


def _photos_search(step, require, text):
    if 'tag' in step:
        text('tag')
        require(len(step['tag']) <= 512, 'tag is too long.')


def _check(step, require, text):
    if 'missing_extension' in step:
        text('missing_extension')
    for key in ('preview_header', 'result_filters_empty', 'start_without_search_help', 'preview_loading_visible', 'preview_loading_or_text_start'):
        if key in step:
            require(type(step[key]) is bool, key + ' needs true or false.')
    if 'sorted_sections' in step:
        require(type(step['sorted_sections']) is bool, 'sorted_sections needs true or false.')
    if 'loaded_later_pages_min' in step:
        minimum = step['loaded_later_pages_min']
        require(type(minimum) is int and minimum > 0, 'loaded_later_pages_min needs a positive number.')
    if 'application_filter' in step:require(type(step['application_filter']) is int and step['application_filter']>=0,'application_filter needs a number that is not negative.')
    for key in ('open_via_contains','size_text'):
        if key in step: text(key,empty=True)
    if 'nas_call_count' in step:
        value=step['nas_call_count']
        require(isinstance(value,dict) and set(value)=={'api','method','comparison','value'}, 'Invalid call check.')
        require(all(isinstance(value[k],str) and value[k] for k in ('api','method')), 'API and method are missing.')
        require(value['comparison'] in ('equal','max','min') and type(value['value']) is int and value['value']>=0,
                'Invalid call comparison.')


def _result_filters(step, require, text):
    for key in ('chips_empty','reset'):
        if key in step:require(type(step[key]) is bool,key+' needs true or false.')
    require(step.get('section') in ('file_type','nas_folder','availability','source'),'Unknown result filter section.')
    values=step.get('values')
    require(isinstance(values,list) and len(values)<=1000 and all(isinstance(v,str) and v.strip() and len(v)<=4096 for v in values),'values needs a list of texts.')
    require(len(set(values))==len(values),'values must not contain duplicates.')
    if 'enter_extension' in step:
        require(step['section'] == 'file_type' and not values
                and isinstance(step['enter_extension'], str)
                and re.fullmatch(r'[A-Za-z0-9_-]{1,32}', step['enter_extension']),
                'enter_extension needs a single extension and an empty list of values.')
    if step['section']=='source':require(all(v in ('all','name','content','both','unknown') for v in values) and ('all' not in values or len(values) == 1), 'Invalid result source.')
    if step['section']=='availability':
        from .storage_status import AVAILABILITY_KEYS
        require(all(v in AVAILABILITY_KEYS and v!='all' for v in values),'Invalid availability.')


def _search_help(step, require, text):
    require(step.get('state') in ('open','close'),'The search help needs state open/close.')


def _dialog(step, require, text):
    require(step.get('name') in ('network_shares','add_storage_location','storage_location_edit'),'Unknown dialog.')
    if 'nas_folder' in step:
        text('nas_folder');require(step['nas_folder'].startswith('/') and '..' not in step['nas_folder'].split('/'),'Invalid NAS folder.')


def _drag_divider(step, require, text):
    require(step.get('divider') in ('list_preview','filter_list','preview_info'),'Unknown splitter.')
    require(type(step.get('pixel')) is int and -2000<=step['pixel']<=2000 and step['pixel']!=0,'pixel needs a shift of up to 2000.')
    require(type(step.get('steps')) is int and 2<=step['steps']<=100,'steps must be between 2 and 100.')


def _pause(step, require, text):
    value=step.get('pause_ms',100)
    require(type(value) is int and 0<=value<=10000,'pause_ms must be between 0 and 10000.')


def _preview_layout(step, require, text):
    require(step.get('value') in ('right','bottom'),'Unknown preview layout.')
    require(step.get('tab') in (None,'document','information'),'Unknown preview tab.')
    if 'information' in step:require(step['information'] in ('beside','tabs','auto'),'Unknown arrangement of the preview information.')
    if 'width' in step:require(type(step['width']) is int and 320<=step['width']<=2000,'The preview width must be between 320 and 2000.')


def _office_sequence(step, require, text):
    names=step.get('names')
    require(isinstance(names,list) and 1<=len(names)<=100 and all(isinstance(v,str) and v.strip() for v in names),'names needs 1 to 100 filenames.')


def _section(step, require, text):
    require(step.get('state') in ('on','off') and step.get('source') in ('universal','drive'),'A section needs source and state on/off.')


def _sort(step, require, text):
    column = step.get('column')
    require(isinstance(column, str) and column in SORT_COLUMNS and type(step.get('descending')) is bool,
            'sort needs a sort column and descending as a true/false value.')


def _check_log(step, require, text):
    if 'from_ms' in step:
        from math import isfinite
        minimum = step['from_ms']
        require(type(minimum) in (int, float) and 0 <= minimum and (type(minimum) is int or isfinite(minimum)),
                'from_ms needs a duration that is not negative.')
    if 'first_picture_ms' in step:require(type(step['first_picture_ms']) in (int,float) and 0<step['first_picture_ms']<=60000,'first_picture_ms needs a positive limit up to 60000 ms.')
    if 'reset' in step:require(type(step['reset']) is bool,'reset needs true or false.')
    events=step.get('events')
    require(isinstance(events,list) and 1<=len(events)<=100 and all(isinstance(v,str) and re.fullmatch(r'[a-z][a-z0-9_]{0,79}',v) for v in events),'events needs valid event names.')
    require(len(set(events))==len(events),'Events must not be given twice.')
    require(type(step.get('max')) is int and step['max']>=0,'max needs a whole number that is not negative.')


def _window_size(step, require, text):
    if 'maximized' in step and type(step['maximized']) is not bool:raise ConfigurationError('maximized must be true or false.')
    require(step.get('window') in {'main_window','settings','storage_location','network_shares','drive_mapping','pdf_check','ocr_languages','ocr_downloads','abbyy','licenses','ocr_language_models','pdf_share','open_confirmation','nas_check','similar_terms','transfers'},'Unknown window for the size check.')
    if step['window']=='settings':
        from .ui.settings_pages import PAGE_KEYS
        require(step.get('page') in PAGE_KEYS,'Unknown settings page.')
    elif 'page' in step:require(False,'page applies only to settings.')
    for key in ('widths','heights'):
        values=step.get(key)
        require(isinstance(values,list) and 1<=len(values)<=12 and all(type(v) is int and 200<=v<=7680 for v in values),key+' needs 1 to 12 sizes between 200 and 7680.')
        require(len(set(values))==len(values),'Sizes must not be given twice.')


def _interface(step, require, text):
    for key, area in (('preview', 'pdf_check'), ('marking_header', 'pdf_check'), ('unreadable_text', 'pdf_check'), ('shortened', 'search_header'), ('await_preparation', 'settings'), ('menu_view', 'main_window')):
        if key in step:
            require(step.get('area') == area and type(step[key]) is bool,
                    f'{key} applies only to {area} and needs true or false.')
    if 'placement_form' in step:
        settings_placement = step.get('area') == 'check_windows' and step.get('name') == 'ocr_downloads'
        audit_placement = step.get('area') == 'pdf_check' and step.get('preview', True)
        require(type(step['placement_form']) is bool and (settings_placement or audit_placement),
                'placement_form applies to ocr_downloads and pdf_check with a preview and needs true or false.')
    if 'max_ms' in step:require(type(step['max_ms']) in (int,float) and 0<step['max_ms']<=60000,'max_ms needs a positive duration up to 60000 ms.')
    if 'folder_clicks' in step:require(step.get('area')=='storage_location' and type(step['folder_clicks']) is int and 1<=step['folder_clicks']<=10,'folder_clicks applies only to the storage location (1 to 10).')


def _interface_area(step, require, text):
    require(step.get('area') in SURFACES,'Unknown area of the interface.')
    if step['area']=='settings':
        from .ui.settings_pages import PAGE_KEYS
        require(step.get('page') in PAGE_KEYS,'Unknown settings page.')
    if 'page' in step:require(step['area']=='settings','page applies only to settings.')
    if step['area']=='my_searches':require(step.get('tab') in ('saved','history'),'Unknown tab in My searches.')
    if 'tab' in step:require(step['area']=='my_searches','tab applies only to My searches.')
    if step['area']=='check_windows':require(step.get('name') in {'setup_guide','ocr_language_models','ocr_languages','ocr_downloads','abbyy','pdf_check','pdf_share','open_confirmation','licenses','nas_check','similar_terms','transfers','drive_mapping'},'Unknown window to check.')
    if 'name' in step:require(step['area']=='check_windows','name applies only to check_windows.')
    if step['area']=='setup_guide' or 'step' in step:
        require(step['area']=='setup_guide' and type(step.get('step')) is int and 1<=step['step']<=5,'The setup guide needs step 1 to 5.')
    if 'values' in step:
        from .storage_status import AVAILABILITY_KEYS
        require(step['area']=='availability' and isinstance(step['values'],list) and all(isinstance(value,str) and value in AVAILABILITY_KEYS and value!='all' for value in step['values']),'Invalid availability choice.')
    if 'remove' in step:require(step['area']=='availability' and type(step['remove']) is bool,'remove applies only to the availability.')
    if 'nas_folder' in step:
        text('nas_folder');require(step['area'] in ('storage_location','network_shares') and (step['nas_folder'].startswith('/') or step['area']=='storage_location' and step['nas_folder']=='connected') and '..' not in step['nas_folder'].split('/'),'Invalid NAS folder.')
    if 'access_kind' in step:
        require(step['area']=='storage_location' and step['access_kind']=='network_share','access_kind applies only to the storage location: network_share.')
    if 'check_write_permission' in step:
        require(step['area'] == 'network_shares' and type(step['check_write_permission']) is bool
                and not step.get('cancellation'), 'The write permission can be checked in the open network shares dialog.')
    if 'cancellation' in step:
        require(step['area'] in ('storage_location','network_shares') and type(step['cancellation']) is bool,'cancellation applies only to the storage location and network shares.')


def _mark_results(step, require, text):
    if 'folder_contains' in step:
        text('folder_contains')


def _mark_several(step, require, text):
    if 'results' not in step:
        values = step.get('names')
        require(isinstance(values,list) and 1<=len(values)<=1000 and all(isinstance(v,str) and v.strip() for v in values),
                'names needs 1 to 1000 filenames.')
        require(len(set(values))==len(values), 'Filenames must not be given twice.')


def _desktop_screenshot(step, require, text):
    require(step.get('foreground') in (None,'browser','explorer','app'),'Unknown foreground.')
    require(type(step.get('focus',False)) is bool,'focus needs true or false.')


def _context_menu(step, require, text):
    if 'expected' in step:
        require(isinstance(step['expected'],list) and all(isinstance(v,str) for v in step['expected']),
                'expected needs an ordered list of texts (without separators).')


def _action(step, require, text):
    require(isinstance(step.get('name'), str) and step['name'] in ACTIONS, 'Unknown result action.')
    require(not step.get('run') or step['name'] in ('show_in_folder','in_file_station'),'Real execution is allowed only for Explorer and File Station.')
    if 'expected_way' in step:
        require(step['name'] in ('open','double_click') and step['expected_way'] in ('file_station','cancel'),'expected_way applies to opening: file_station/cancel.')
        require(not step.get('run',False),'The ways for the manual check stay recorded.')
    require(step.get('key') in (None,'shift_key','ctrl'), 'Unknown key.')
    require('key' not in step or step['name']=='double_click', 'key applies only to double_click.')


def _filter_selection(step, require, text):
    from .ui.filter_picker import field_names
    text('search_text','',empty=True)
    if 'choose' in step:
        names = field_names()
        require(step['choose'] in names or step['choose'] in names.values(), 'Unknown filter field.')


def _view(step, require, text):
    require(step.get('value') in VIEWS, 'Unknown view.')


def _scroll(step, require, text):
    require(step.get('direction') in ('down','up'), 'The scroll direction is missing.')
    require(type(step.get('pages')) is int and 1<=step['pages']<=50, 'pages must be between 1 and 50.')
    value=step.get('wait_ms',200)
    require(type(value) is int and 0<=value<=10000, 'wait_ms must be between 0 and 10000.')


def _match(step, require, text):
    validate_match(step, require, text)


def _pdf_search(step, require, text):
    text('word')
    for key in ('forward','back'):
        value=step.get(key,0)
        require(type(value) is int and 0<=value<=1000, f'{key} must be between 0 and 1000.')


def _downloads(step, require, text):
    step['action']
    require(step.get('operation') in ('list','clear'), 'Unknown cache action.')
    require(step['operation']!='clear' or step.get('confirmed') is True, 'Clearing the cache needs confirmed: true.')


def _setting(step, require, text):
    if step.get('key') in ('hide_recycle','preview_visible','expand_default','remember_related_choices','sections'):
        require(type(step.get('value')) is bool, 'This display setting needs true or false.')


def _source(step, require, text):
    if 'source' in step:
        require(step['source'] in ('universal','drive'), 'Unknown result source.')


def _results(step, require, text):
    action = step['action']
    if 'results' in step:
        require(not (action=='mark_several' and 'names' in step),'Give either names or results.')
        references=step['results'] if action=='mark_several' else [step['results']]
        require(isinstance(references,list) and 1<=len(references)<=1000,'Invalid list of results.')
        for reference in references:
            require(isinstance(reference,dict) and not set(reference)-{'name','source','folder_contains'},'Invalid result reference.')
            require(isinstance(reference.get('name'),str) and bool(reference['name'].strip()),
                    'The name of the result is missing.')
            require(reference.get('source') in (None,'universal','drive'),'Unknown result source.')
            require('folder_contains' not in reference or isinstance(reference['folder_contains'],str),'Invalid part of a folder.')


def _flags(step, require, text):
    for key in ('run','confirmed'):
        if key in step:
            require(type(step[key]) is bool, f'{key} needs true or false.')


# Checks of each action, in this order. Afterwards the common values are checked (``COMMON``).
CHECKS = {
    **dict.fromkeys(OPERATOR_KEYS, (_operator,)),
    **dict.fromkeys(OPERATOR_HELP_KEYS, (_operator_help,)),
    **dict.fromkeys(OPERATOR_TERM_KEYS, (_operator_terms,)),
    **dict.fromkeys(REWORK_44_KEYS, (_rework_44,)),
    'language_check': (_language,),
    'text_comparison': (_language,),
    'language_restart': (_language,),
    'b_terms_real': (_b_terms_real,),
    'results_load_more_3000': (_results_load_more_3000,),
    'paint': (_paint,),
    'sort_load': (_sort_load,),
    'tls_context': (_tls_context,),
    'network_location': (_network_location,),
    'rework_36': (_rework,),
    'rework_37_38': (_rework,),
    'rework_41': (_rework,),
    'settings_height': (_settings_height,),
    'real_network': (_real_network,),
    'real_search_words': (_real_search_words,),
    'real_map': (_real_map,),
    'stall_kind': (_stall_kind,),
    'real_stall': (_real_stall,),
    'close_subprocess': (_close_subprocess,),
    'search_words_replace': (_typed_text, _search_words_replace),
    'search_words_meant': (_typed_text, _chosen_word, _search_words_meant),
    'search_words_menu': (_typed_text, _chosen_word, _search_words_menu),
    'spellcheck_setup': (_typed_text,),
    'saved_search_text': (_typed_text,),
    'did_you_mean': (_did_you_mean,),
    'operator_undo': (_operator_undo,),
    'as_typed_offer': (_as_typed,),
    'as_typed_protection': (_as_typed,),
    'real_as_typed': (_as_typed,),
    'repetition_1600': (_filename_spellings,),
    'spellings_variants': (_filename_spellings,),
    'spellings': (_filename_spellings,),
    'real_spellings': (_filename_spellings,),
    'spellings_content_variants': (_content_spellings,),
    'spellings_content_acceptance': (_content_spellings,),
    'spellings_content': (_content_spellings,),
    'real_spellings_content': (_content_spellings,),
    'splash': (_start_screen,),
    'real_start': (_start_screen,),
    'loading': (_loading,),
    'real_loading': (_loading,),
    'terms_window': (_terms_window,),
    'search_button_load_more': (_search_button_load_more,),
    'search_filter_chips': (_search_filter_chips,),
    'spellcheck_build': (_spellcheck_build,),
    'spellcheck_cases': (_spellcheck_cases,),
    'spellcheck_languages': (_spellcheck_languages,),
    'map_album': (_map_album,),
    'accounts_search': (_accounts_search,),
    'photos_mapping': (_photos_path,),
    'photos_file_information': (_photos_path,),
    'photos_search': (_photos_search,),
    'check': (_check,),
    'result_filters': (_result_filters,),
    'search_help': (_search_help,),
    'dialog': (_dialog,),
    'drag_divider': (_drag_divider, _pause),
    'office_sequence': (_pause, _office_sequence),
    'preview_layout': (_preview_layout,),
    'section': (_section,),
    'sort': (_sort,),
    'check_log': (_check_log,),
    'window_size': (_window_size,),
    'interface': (_interface, _interface_area),
    'mark_results': (_mark_results,),
    'mark_several': (_mark_several,),
    'desktop_screenshot': (_desktop_screenshot,),
    'context_menu': (_context_menu,),
    'action': (_action,),
    'filter_selection': (_filter_selection,),
    'view': (_view,),
    'scroll': (_scroll,),
    'match': (_match,),
    'real_match': (_match,),
    'pdf_search': (_pdf_search,),
    'downloads': (_downloads,),
    'setting': (_setting,),
}
COMMON = (_source, _results, _flags)
# Actions whose values of the same name mean something else.
OWN_VALUES = {'language_check', 'language_restart', 'loading', 'paint', 'real_loading', 'text_comparison'}


def require(ok, message):
    if not ok:
        raise ConfigurationError(message)


def validate_extended(step):
    def text(key, default=None, empty=False):
        value = step.get(key, default)
        require(isinstance(value, str) and (empty or bool(value.strip())) and len(value) <= 4096,
                f'{key} needs a valid text.')

    action = step['action']
    for check in CHECKS.get(action, ()):
        check(step, require, text)
    if action not in OWN_VALUES:
        for check in COMMON:
            check(step, require, text)


OPERATOR_COMMANDS = ('Ausschließen (NOT)', 'Alternative hinzufügen (OR)', 'Als Phrase', 'Wortanfang (*)')
TYPED_CASES = ('offer', 'click', 'both_deliver', 'typed_empty', 'without_results', 'self_chosen', 'probe_error',
               'text_changed', 'result_filters_priority', 'no_new_probes')
TYPED_PROTECTION = ('selection_remember', 'not_as_error', 'offer', 'only_as_typed')
TYPED_AFTER = ('paging', 'sort', 'result_filters')
TYPED_FLAGS = ('own_query_id', 'start_after_first_page', 'picture', 'no_banner', 'field_unchanged',
               'not_in_did_you_mean', 'marking', 'searched_again', 'offer_afterwards', 'replaced_again', 'wavy_again',
               'offer', 'include_off', 'button_highlighted', 'message', 'discarded', 'result_filters_empty',
               'only_result_filters_message', 'restart', 'replaced', 'wavy', 'error_1600', 'main_search_unchanged',
               'without_probes')


def validate_typed_offer(step, require, text):
    """Steps ``as_typed_offer``, ``as_typed_protection`` and ``real_as_typed`` (plan 0481)."""
    action = step['action']

    def words(key):
        value = step.get(key, [])
        require(isinstance(value, list) and len(value) <= 10 and all(isinstance(item, str) and item.strip()
                                                                      and len(item) <= 100 for item in value),
                f'{action}: {key} is a list of words.')

    for key in TYPED_FLAGS:
        require(key not in step or type(step[key]) is bool, f'{action}: {key} is true or false.')
    for key in ('probes', 'probes_size', 'probe_duration_ms', 'more_probes', 'offer_max_ms'):
        require(key not in step or (type(step[key]) is int and 0 <= step[key] <= 60000), f'{action}: {key} is a whole number from 0.')
    for key in ('expected_text', 'line_tooltip', 'menu_sentence', 'menu_action', 'expected_field', 'own_word',
                'type_again', 'button', 'sentence', 'probe_raises', 'type_meanwhile', 'line_kind', 'place'):
        if key in step:
            text(key)
    if action == 'as_typed_offer':
        require(step.get('case') in TYPED_CASES, f'as_typed_offer needs case from {", ".join(TYPED_CASES)}.')
        text('type')
        require(len(step['type']) <= 200, 'type is too long.')
        words('delivers')
        words('does_not_deliver')
        require('choose' not in step or (isinstance(step['choose'], list) and len(step['choose']) == 2
                                         and all(isinstance(item, str) and item for item in step['choose'])),
                'as_typed_offer: choose is [word, choice].')
        require('way' not in step or step['way'] in ('menu', 'empty_area'),
                'as_typed_offer: way is menu or empty_area.')
        require('place' not in step or step['place'] == 'empty_area', 'as_typed_offer: ort is empty_area.')
        require('line_kind' not in step or step['line_kind'] in ('typo', 'choice'), 'as_typed_offer: line_kind is typo.')
        notes = step.get('menu_notes', {})
        require(isinstance(notes, dict) and all(isinstance(key, str) and isinstance(value, str) for key, value in notes.items()),
                'as_typed_offer: menu_notes is {word: note}.')
        require(all(isinstance(item, str) and item in TYPED_AFTER for item in step.get('afterwards', [])),
                f'as_typed_offer: afterwards from {", ".join(TYPED_AFTER)}.')
        # Comparison without probes only in the sequence that loads more pages (case no_new_probes).
        require(not step.get('without_probes') or step['case'] == 'no_new_probes',
                'as_typed_offer: without_probes only in the case no_new_probes.')
    elif action == 'as_typed_protection':
        require(step.get('way') in TYPED_PROTECTION, f'as_typed_protection needs way from {", ".join(TYPED_PROTECTION)}.')
        text('type')
        require(type(step.get('replaced')) is bool, 'as_typed_protection needs replaced (true/false).')
    else:
        text('word')
        text('correction_simulated')
        require(type(step.get('offer')) is bool, 'real_as_typed needs offer (true/false).')


def validate_spellings(step, require, text):
    """Steps ``repetition_1600``, ``spellings_variants``, ``spellings`` and ``real_spellings`` (plan
    0490)."""
    from .test_run_spellings import AFTER_ACTIONS, REPEAT_CASES, SORTINGS, SPELLING_CASES

    action = step['action']

    def flag(key):
        require(key not in step or type(step[key]) is bool, f'{action}: {key} is true or false.')

    def number(key, maximum=100000):
        require(key not in step or (type(step[key]) is int and 0 <= step[key] <= maximum),
                f'{action}: {key} is a whole number from 0 to {maximum}.')

    def words(key):
        value = step.get(key, [])
        require(isinstance(value, list) and len(value) <= 20 and all(isinstance(item, str) and item.strip()
                                                                      and len(item) <= 100 for item in value),
                f'{action}: {key} is a list of words.')

    def counts(key):
        value = step.get(key, {})
        require(isinstance(value, dict) and len(value) <= 20 and all(
            isinstance(name, str) and name.strip() and type(amount) is int and 0 <= amount <= 1000
            for name, amount in value.items()), f'{action}: {key} is {{word: number}}.')

    if action == 'repetition_1600':
        require(step.get('case') in REPEAT_CASES, f'repetition_1600 needs case from {", ".join(REPEAT_CASES)}.')
        for key in ('serials_rise', 'query_id_equal'):
            flag(key)
        number('success_after_attempt', 3)
        require('success_after_attempt' not in step or step['success_after_attempt'] >= 1,
                'repetition_1600: success_after_attempt from 1.')
        return
    if action == 'spellings_variants':
        require(('word' in step) != ('search' in step), 'spellings_variants needs word or search.')
        if 'word' in step:
            text('word')
            words('contains')
            words('does_not_contain')
        else:
            text('search')
            require(len(step['search']) <= 200, 'spellings_variants: search is too long.')
            words('words')
        return
    text('type')
    require(len(step['type']) <= 200, f'{action}: type is too long.')
    if 'sorting' in step:
        require(step['sorting'] in SORTINGS, f'{action}: sorting must be one of {", ".join(SORTINGS)}.')
    for key in ('normal', 'section_number', 'counting', 'requests_size', 'already_normal', 'shown', 'shown_afterwards',
                'requests_variants', 'more_variant_searches', 'counting_normal', 'max_ms_after_first_page',
                'room_wait_page_max_ms', 'variants_duration_ms'):
        number(key)
    for key in ('section_first', 'picture', 'own_query_id', 'start_after_first_page', 'per_account', 'selection_stays',
                'did_you_mean', 'empty_state', 'sections', 'back_relevance', 'result_filters_section', 'section',
                'setting', 'line_without', 'discarded', 'message', 'error_1600', 'counting_with_field',
                'main_search_unchanged', 'did_you_mean_meanwhile'):
        flag(key)
    for key in ('section_title', 'line', 'condition_field', 'result_filters_meanwhile', 'footer_meanwhile',
                'type_meanwhile', 'counting_with_field_raises', 'variant_search_raises', 'file',
                'empty_title_meanwhile', 'empty_text_meanwhile'):
        if key in step:
            text(key)
    if 'empty_text' in step:
        text('empty_text', empty=True)
    if action == 'real_spellings':
        require(type(step.get('notice', True)) is bool, 'real_spellings: notice is true or false.')
        return
    require(step.get('case') in SPELLING_CASES, f'spellings needs case from {", ".join(SPELLING_CASES)}.')
    counts('variants')
    counts('result_filters')
    words('tick')
    words('tick_afterwards')
    require(isinstance(step.get('search_word_of_variant_search', ''), str),
            'spellings: search_word_of_variant_search is text (may be empty).')
    require('notice' not in step or isinstance(step['notice'], str), 'spellings: notice is a sentence.')
    require('search_scope' not in step or step['search_scope'] == 'content', 'spellings: search_scope is content.')
    require(isinstance(step.get('afterwards', []), list) and all(item in AFTER_ACTIONS for item in step.get('afterwards', [])),
            f'spellings: afterwards from {", ".join(AFTER_ACTIONS)}.')


# Splash screen and start measurement, plan 0500c.
START_SCREEN_CASES = ('sequence', 'main_process_ends', 'stall', 'dialog_before', 'update_lang')
EXTRA_KEYS.update({
    'splash': {'case', 'steps', 'closes_when_done_ms', 'picture', 'closes_after_ms', 'standstill_s',
                  'state', 'closed_before_dialog',
                  # Case update_lang.
                  'update_duration_s', 'no_response', 'steps_begin_with'},
    'real_start': {'repetitions', 'extra_cost_splash_max_ms', 'app_ready'},
})


def validate_start_screen(step, require):
    """``splash`` (cases from ``START_SCREEN_CASES``) and ``real_start``."""
    action = step['action']

    def number(key, low, high):
        require(key not in step or (type(step[key]) is int and low <= step[key] <= high),
                f'{action}: {key} is a whole number from {low} to {high}.')

    if action == 'real_start':
        number('repetitions', 1, 10)
        number('extra_cost_splash_max_ms', 0, 10000)
        require(type(step.get('app_ready', True)) is bool, 'real_start: app_ready is true or false.')
        return
    case = step.get('case')
    require(case in START_SCREEN_CASES, f'splash needs case from {", ".join(START_SCREEN_CASES)}.')
    allowed = {'sequence': {'steps', 'closes_when_done_ms', 'picture'},
               'main_process_ends': {'closes_after_ms'},
               'stall': {'standstill_s', 'state', 'picture'},
               'dialog_before': {'closed_before_dialog'},
               'update_lang': {'update_duration_s', 'no_response', 'steps_begin_with'}}[case]
    require(not set(step) - allowed - {'action', 'case'}, f'splash: parameters not allowed for case {case}.')
    if 'steps' in step:
        value = step['steps']
        require(isinstance(value, list) and 1 <= len(value) <= 4
                and all(isinstance(item, str) and item.strip() and len(item) <= 100 for item in value),
                'splash: steps is a list of step texts.')
    number('closes_when_done_ms', 50, 10000)
    number('closes_after_ms', 200, 10000)
    number('standstill_s', 16, 60)
    require('state' not in step or step['state'] == 'no_response',
            'splash: state is no_response.')
    if 'steps_begin_with' in step:
        value = step['steps_begin_with']
        require(isinstance(value, list) and 1 <= len(value) <= 4
                and all(isinstance(item, str) and item.strip() and len(item) <= 100 for item in value),
                'splash: steps_begin_with is a list of step texts.')
    number('update_duration_s', 16, 120)
    for key in ('picture', 'closed_before_dialog', 'no_response'):
        require(key not in step or type(step[key]) is bool, f'splash: {key} is true or false.')


# Loading and memory (plan 0530).
LOAD_CASE_KEYS = {
    'load_step_setting': {'rows_performance', 'no_longer', 'load_step_default', 'picture'},
    'load_step': {'load_step', 'results', 'loaded', 'pages', 'footer', 'buttons', 'picture', 'click',
                    'same_query_id', 'terms', 'term_started', 'loaded_afterwards', 'accounts',
                    'drive_results', 'drive_loaded'},
    'cancel': {'load_step', 'results', 'cancel_after', 'footer', 'buttons', 'error_temporary'},
    'no_scroll': {'load_step', 'results', 'scroll_to_end', 'loaded'},
    'sort_partial': {'load_step', 'results', 'sorting', 'notice', 'loaded', 'picture'},
    'memory_setting': {'memory_mb', 'standard_mb', 'display', 'input_mb', 'display_afterwards'},
    'memory_limit': {'result_memory_mb', 'load_step', 'results', 'snippets_per_result', 'loaded_max',
                        'footer', 'buttons', 'drive_results', 'drive_loaded_max'},
    'end_nas': {'load_step', 'results', 'page_fails_from', 'error', 'repetitions', 'footer', 'buttons',
                 'picture', 'drive_results', 'drive_fails_from', 'drive_footer', 'drive_repetitions'},
    'migration': {'old', 'new', 'not_taken_over'},
    'cancellation_connection': {'request_duration_ms', 'cancel_after_ms', 'back_max_ms', 'result',
                           'room_free', 'close', 'ended_max_ms', 'killed'},
    'footer_narrow': {'window_width', 'load_step', 'results', 'buttons_visible', 'overlap', 'picture'},
    'memory_measurement': {'results', 'snippets_per_result', 'deviation_max_factor', 'report'},
}
EXTRA_KEYS.update({
    'loading': {'case'} | set().union(*LOAD_CASE_KEYS.values()),
    'real_loading': {'type', 'load_step', 'expected_loaded', 'clicks', 'sorting_afterwards', 'picture', 'without_stop'},
})
LOAD_NUMBERS = {'load_step': (0, 1_000_000), 'results': (0, 200_000), 'loaded': (0, 200_000),
                'loaded_afterwards': (0, 200_000), 'drive_results': (0, 200_000), 'drive_loaded': (0, 200_000),
                'cancel_after': (1, 200_000), 'memory_mb': (1, 16 * 1024 * 1024),
                'standard_mb': (1, 16 * 1024 * 1024), 'input_mb': (1, 1024 * 1024),
                'result_memory_mb': (1, 1024 * 1024), 'snippets_per_result': (0, 20),
                'loaded_max': (0, 200_000), 'drive_loaded_max': (0, 200_000),
                'page_fails_from': (1, 200_000), 'repetitions': (0, 10), 'drive_fails_from': (1, 200_000),
                'drive_repetitions': (0, 10), 'request_duration_ms': (100, 120_000),
                'cancel_after_ms': (0, 60_000), 'back_max_ms': (1, 60_000),
                'ended_max_ms': (1, 60_000), 'window_width': (400, 4096), 'expected_loaded': (0, 200_000),
                'deviation_max_factor': (1, 100)}
LOAD_FLAGS = ('picture', 'same_query_id', 'term_started', 'scroll_to_end', 'room_free', 'close',
              'killed', 'buttons_visible', 'overlap', 'report', 'without_stop')
LOAD_BUTTONS = ('Nächste ', 'Alle laden', 'Erneut versuchen')


def validate_loading(step, require):
    """``loading`` (cases from ``LOAD_CASE_KEYS``) and ``real_loading``."""
    from .test_run_loading import SORTINGS

    action = step['action']
    for key, (low, high) in LOAD_NUMBERS.items():
        if key in step:
            require(type(step[key]) is int and low <= step[key] <= high,
                    f'{action}: {key} is a whole number from {low} to {high}.')
    for key in LOAD_FLAGS:
        require(key not in step or type(step[key]) is bool, f'{action}: {key} is true or false.')

    def button(value):
        return isinstance(value, str) and any(value == name or value.startswith(name) and name.endswith(' ')
                                              for name in LOAD_BUTTONS)

    def texts(key, check=lambda value: isinstance(value, str) and 0 < len(value) <= 200, most=10):
        require(key not in step or (isinstance(step[key], list) and len(step[key]) <= most
                                    and all(check(value) for value in step[key])), f'{action}: {key} is a list.')

    def counts(key):
        value = step.get(key, {})
        require(isinstance(value, dict) and len(value) <= 4 and all(
            isinstance(name, str) and 0 < len(name) <= 40 and type(count) is int and 0 <= count <= 200_000
            for name, count in value.items()), f'{action}: {key} gives names and numbers of results.')

    for key in ('footer', 'display', 'display_afterwards', 'drive_footer', 'error', 'error_temporary',
                'result'):
        require(key not in step or isinstance(step[key], str) and 0 < len(step[key]) <= 200,
                f'{action}: {key} is a text.')
    texts('buttons', button)
    texts('clicks', button)
    require('click' not in step or button(step['click']), f'{action}: click names a button of the footer.')
    if action == 'real_loading':
        require(isinstance(step.get('type'), str) and 0 < len(step['type'].strip()) <= 200,
                'real_loading needs type.')
        require('load_step' in step, 'real_loading needs load_step.')
        require(step.get('sorting_afterwards', 'date') in SORTINGS, 'real_loading: sorting_afterwards unknown.')
        return
    case = step.get('case')
    require(case in LOAD_CASE_KEYS, f'loading needs case from {", ".join(LOAD_CASE_KEYS)}.')
    require(not set(step) - LOAD_CASE_KEYS[case] - {'action', 'case'}, 'loading: parameters not allowed for case '
                                                                       f'{case}.')
    texts('rows_performance')
    texts('no_longer')
    texts('pages', lambda value: type(value) is int and 1 <= value <= 100, most=2000)
    texts('not_taken_over')
    counts('terms')
    counts('accounts')
    require(step.get('sorting', 'date') in SORTINGS, 'loading: sorting unknown.')
    require('notice' not in step or step['notice'] is None or isinstance(step['notice'], str),
            'loading: notice is a text or null.')
    for key in ('old', 'new'):
        require(key not in step or isinstance(step[key], dict), f'loading: {key} is an object.')
    required = {'load_step': ('load_step',), 'cancel': ('results',), 'sort_partial': ('sorting',),
                'memory_setting': ('memory_mb', 'standard_mb'), 'memory_limit': ('result_memory_mb',),
                'migration': ('old', 'new'), 'cancellation_connection': ('request_duration_ms',),
                'footer_narrow': ('window_width',), 'memory_measurement': ('results',)}.get(case, ())
    require(all(key in step for key in required), f'loading: fall {case} needs {", ".join(required)}.')
    require(case != 'cancel' or ('cancel_after' in step) != ('error_temporary' in step),
            'loading: cancel gives cancel_after or error_temporary.')
    require(case != 'end_nas' or ('page_fails_from' in step) != ('drive_fails_from' in step),
            'loading: end_nas gives page_fails_from or drive_fails_from.')
    require('input_mb' not in step or 'display_afterwards' in step, 'loading: input_mb needs display_afterwards.')
    require(not step.get('close') or 'ended_max_ms' in step,
            'loading: close needs ended_max_ms.')

def validate_match(step, require, text):
    from .test_run_match import ARTS, BUTTONS, CASES, COUNTER

    action = step['action']
    text('search_word', 'rechnung' if action == 'match' else None)
    if 'search_word' in step:
        require(len(step['search_word']) <= 128, f'{action}: search_word may have at most 128 characters.')
    for key in ('file', 'preview_search_text', 'found_as', 'found_as_text', 'own_term',
                'header_text', 'notice'):
        if key in step:
            text(key)
    if action == 'real_match':
        text('file')
        require(isinstance(step.get('folder_like_plan'), str)
                and re.fullmatch(r'[0-9]{4}', step['folder_like_plan']),
                'real_match: folder_like_plan needs a plan number with four digits.')
    else:
        require(step.get('case') in CASES, 'match: unknown case.')
        if 'kind' in step:
            require(isinstance(step['kind'], str) and step['kind'] in ARTS and 'found_as' in step,
                    'match: unknown kind, or found_as is missing.')
        if 'pdf_text' in step:
            lines = step['pdf_text']
            require(isinstance(lines, list) and 1 <= len(lines) <= 100
                    and all(isinstance(line, str) and len(line) <= 200 and '\n' not in line and '\r' not in line
                            for line in lines)
                    and 1 <= len(set(''.join(lines))) <= 224, 'match: pdf_text needs 1 to 100 PDF lines.')
    for key in ('source_before', 'source_after'):
        if key in step:
            require(step[key] in ('nas', 'document'), f'{action}: {key} must be nas or document.')
    if 'area_place' in step:
        require(step['area_place'] in ('right_column', 'below_document'),
                'match: area_place must be right_column or below_document.')
    for key in ('counter_equal', 'jump_to_place', 'area_visible_throughout', 'collapse',
                'collapsed_after_switch', 'counter_in_header', 'collapsed_after_restart', 'area_visible', 'scroll_bar',
                'place_in_snippet_visible', 'current_place_highlighted',
                'above_file_information', 'file_information_off'):
        if key in step:
            require(type(step[key]) is bool, f'{action}: {key} must be true or false.')
    for key, lower, upper in (
        ('nas_snippets', 0, 100), ('nas_snippet_chars', 1, 20000), ('files', 1, 20),
        ('loading_delayed_ms', 0, 10000), ('results_switch', 0, 19), ('switch', 0, 100),
        ('no_stall_over_ms', 1, 10000), ('rows_max', 1, 20), ('switch_nas_document', 0, 100),
        ('switch_nas_document_max', 0, 100), ('visibility_changes_max', 0, 100),
        ('counter_min', 0, 10000),
    ):
        if key in step:
            require(type(step[key]) is int and lower <= step[key] <= upper,
                    f'{action}: {key} must be between {lower} and {upper}.')
    if 'place_centered_deviation_rows_max' in step:
        limit = step['place_centered_deviation_rows_max']
        require(type(limit) in (int, float) and 0 <= limit <= 4,
                f'{action}: the deviation from the center of the match must be between 0 and 4 lines.')
    if 'counter' in step:
        require(isinstance(step['counter'], str) and re.fullmatch(COUNTER, step['counter']),
                f'{action}: counter must have the format n / m.')
    for key in ('clicks', 'clicks_while_loading'):
        if key in step:
            sequence = step[key]
            require(isinstance(sequence, list) and len(sequence) <= 100 and all(
                isinstance(click, list) and len(click) == 2 and isinstance(click[0], str) and click[0] in BUTTONS
                and isinstance(click[1], str) and re.fullmatch(COUNTER, click[1]) for click in sequence),
                f'{action}: {key} needs pairs of button and counter.')
