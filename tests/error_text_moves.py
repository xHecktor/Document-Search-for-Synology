"""Recorded place of an error text (``fixtures/texts_de/error_texts.json``) and the function that raises it now."""

MOVED = {
    'document_search/config/settings:Config.from_settings #2': 'document_search/config/settings:Config._read_accounts',
    'document_search/config/settings:Config.from_settings #3':
        'document_search/config/settings:Config._read_accounts #2',
    'document_search/config/settings:Config.from_settings #4':
        'document_search/config/settings:Config.from_settings #2',
    'document_search/config/settings:Config._from_flat #4': 'document_search/config/settings:_check_choices',
    'document_search/config/settings:Config._from_flat #5': 'document_search/config/settings:_download_rules',
    'document_search/config/settings:Config._from_flat #6': 'document_search/config/settings:_download_rules #2',
    'document_search/config/settings:Config._from_flat #7': 'document_search/config/settings:_download_rules #3',
    'document_search/config/settings:Config._from_flat #8': 'document_search/config/settings:_download_rules #4',
    'document_search/config/settings:Config._from_flat #9': 'document_search/config/settings:Config._from_flat #4',
    'document_search/config/settings:Config._from_flat #10': 'document_search/config/settings:Config._from_flat #5',
    'document_search/config/settings:Config._from_flat #11': 'document_search/config/settings:_search_languages',
    'document_search/config/settings:Config._from_flat #12': 'document_search/config/settings:_search_languages #2',
    'document_search/config/settings:Config._from_flat.web_access': 'document_search/config/settings:_web_access',
    'document_search/installer_updates:_open': 'document_search/installer_updates:_allowed_address',
    'document_search/installer_updates:_open #2': 'document_search/installer_updates:_allowed_address #2',
    'document_search/installer_updates:_open #3': 'document_search/installer_updates:_allowed_address #3',
    'document_search/installer_updates:_open #4': 'document_search/installer_updates:_open',
    'document_search/installer_updates:download #6': 'document_search/installer_updates:_receive #2',
    'document_search/installer_updates:download #7': 'document_search/installer_updates:_receive',
    'document_search/installer_updates:download #8': 'document_search/installer_updates:download #6',
    'document_search/installer_updates:download #9': 'document_search/installer_updates:download #7',
    'document_search/installer_updates:download #10': 'document_search/installer_updates:_move_to_free_name',
    'document_search/installer_updates:download #11': 'document_search/installer_updates:download #8',
    'document_search/preview/reader:read_document_bytes #3': 'document_search/preview/reader:_read_open',
    'document_search/preview/reader:read_document_bytes #4': 'document_search/preview/reader:_read_open #2',
    'document_search/preview/reader:read_document_bytes #5': 'document_search/preview/reader:_read_open #3',
    'document_search/preview/reader:read_document_bytes #6': 'document_search/preview/reader:_read_open #4',
    'document_search/preview/reader:read_document_bytes #7': 'document_search/preview/reader:read_document_bytes #3',
    'document_search/preview/reader:read_document_bytes #8': 'document_search/preview/reader:read_document_bytes #4',
    'document_search/preview/reader:read_document_bytes #9': 'document_search/preview/reader:read_document_bytes #5',
    'document_search/preview/reader:read_preview #3': 'document_search/preview/reader:_document_text',
    'document_search/preview/reader:read_preview #4': 'document_search/preview/reader:_document_text #2',
    'document_search/preview/reader:read_preview #5': 'document_search/preview/reader:read_preview #3',
    'document_search/search/filters:Filters.criteria': 'document_search/search/filters:Filters._file_clauses',
    'document_search/search/filters:Filters.criteria #2': 'document_search/search/filters:Filters._file_clauses #2',
    'document_search/search/result_filters:ResultFilters.__post_init__':
        'document_search/search/result_filters:ResultFilters._normalize_sizes',
    'document_search/search/result_filters:ResultFilters.__post_init__ #2':
        'document_search/search/result_filters:ResultFilters._check_capture_dates',
    'document_search/search/result_filters:ResultFilters.__post_init__ #3':
        'document_search/search/result_filters:ResultFilters._normalize_availability',
    'document_search/search/result_filters:ResultFilters.__post_init__ #4':
        'document_search/search/result_filters:ResultFilters._normalize_availability #2',
    'document_search/search/result_filters:ResultFilters.__post_init__ #5':
        'document_search/search/result_filters:ResultFilters._normalize_locations',
    'document_search/search/result_filters:ResultFilters.__post_init__ #6':
        'document_search/search/result_filters:ResultFilters._normalize_accounts',
    'document_search/search/result_filters:ResultFilters.__post_init__ #7':
        'document_search/search/result_filters:ResultFilters._check_simple_values',
    'document_search/search/result_filters:ResultFilters.__post_init__ #8':
        'document_search/search/result_filters:ResultFilters._normalize_sources',
    'document_search/search/result_filters:ResultFilters.__post_init__ #9':
        'document_search/search/result_filters:ResultFilters._normalize_map',
    'document_search/search/result_filters:ResultFilters.__post_init__ #10':
        'document_search/search/result_filters:ResultFilters._normalize_map #2',
    'document_search/search/result_filters:ResultFilters.__post_init__ #11':
        'document_search/search/result_filters:ResultFilters._normalize_map #3',
    'document_search/search/result_filters:ResultFilters.__post_init__ #12':
        'document_search/search/result_filters:ResultFilters._normalize_selections',
    'document_search/search/service:DocumentService.obtain_file #3':
        'document_search/search/service:DocumentService._check_confirmed_size',
    'document_search/search/service:DocumentService.obtain_file #4':
        'document_search/search/service:DocumentService._check_confirmed_size #2',
    'document_search/search/service:DocumentService.preview #2':
        'document_search/search/service:DocumentService._windows_preview',
}
