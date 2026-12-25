"""Recorded place of an error text (``fixtures/texts_de/error_texts.json``) and the function that raises it now."""

MOVED = {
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
