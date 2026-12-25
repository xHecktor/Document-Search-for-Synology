"""Reload a retained settings dialog from the current, committed configuration."""
from PySide6.QtCore import QSignalBlocker
from .settings_pages import ATTRIBUTE_PAGES, set_file_limits, update_download_directory
from ..config.settings import FILE_LIMIT_DEFAULTS


SETTLE_PASSES = 3


def settle_steps(dialog):
    """Resolve nested form wrapping before Qt paints the completed page, one pass over all layouts per step.

    Ends early when a pass moved nothing: a further pass would compute the same again."""
    from PySide6.QtWidgets import QWidget
    from shiboken6 import isValid
    host=dialog.tabs.stack.currentWidget()
    widgets=[dialog,dialog.tabs,dialog.tabs.stack,host,*host.findChildren(QWidget)]
    for widget in widgets:widget.ensurePolished()
    before=None
    for _ in range(SETTLE_PASSES):
        widgets=[widget for widget in widgets if isValid(widget)]
        for widget in widgets:
            layout=widget.layout()
            if layout is not None:
                layout.invalidate();layout.activate();layout.setGeometry(widget.rect())
        after=[QWidget.geometry(widget) for widget in widgets]
        if after==before:return
        before=after
        yield


def set_field_values(dialog, config):
    """Fields of the built pages take the stored values without reporting a change."""
    aliases = {'url':'dsm_url', 'timeout':'timeout_seconds', 'ca':'ca_bundle',
               'office':'office_executable', 'logging_enabled':'diagnostic_logging'}
    for name in ATTRIBUTE_PAGES:
        if name in FILE_LIMIT_DEFAULTS:continue
        if ATTRIBUTE_PAGES[name] not in dialog._built_pages:continue
        key = aliases.get(name, name)
        if not hasattr(config, key) or name not in dialog.__dict__:continue
        widget = dialog.__dict__[name]
        value = getattr(config, key)
        if not hasattr(widget, 'blockSignals'):continue
        with QSignalBlocker(widget):
            if hasattr(widget, 'setChecked'):widget.setChecked(value)
            elif hasattr(widget, 'findData'):widget.setCurrentIndex(widget.findData(value))
            elif hasattr(widget, 'setValue'):widget.setValue(value)
            elif hasattr(widget, 'setText'):widget.setText(value)


def reload_pages(dialog, config):
    """Parts of the built pages that are more than one field."""
    if 'nas_devices' in dialog.__dict__:
        dialog.nas_devices.reload(config)
    if 'photos' in dialog._built_pages:
        from .settings_pages import load_photo_accounts
        load_photo_accounts(dialog)
    if 'accounts' in dialog._built_pages:
        dialog.account_settings.reload()
    if 'connection_timer' in dialog.__dict__:dialog.connection_timer.stop()
    if 'processing' in dialog._built_pages and 'placement' in dialog.__dict__:
        dialog.placement.defaults = config
        dialog.placement.apply_values(config.to_settings())
    if 'processing' in dialog._built_pages and 'processing_tasks' in dialog.__dict__:
        dialog.processing_tasks.default_name = config.abbyy_task_name
        dialog.processing_tasks.refresh()
    if 'storage' in dialog._built_pages:
        dialog.storage_accounts.reload(config)
    # Dependent states must be recalculated after signals were blocked above.
    if 'files' in dialog._built_pages:
        set_file_limits(dialog, {key: getattr(config, key) for key in FILE_LIMIT_DEFAULTS})
        update_download_directory(dialog)
    if 'processing' in dialog._built_pages:dialog.refresh_ocr_options()
    if 'connection' in dialog._built_pages:
        from .settings_structure import refresh_connection
        refresh_connection(dialog)
    if 'search' in dialog._built_pages:
        from .settings_dictionaries import reload_languages
        reload_languages(dialog)
    if 'programs' in dialog._built_pages:
        dialog.refresh_program_paths()
        dialog.refresh()
        if 'program_settings' in dialog.__dict__:dialog.program_settings.selected()


def reload_values(dialog, config):
    dialog._dirty_ready = False
    try:
        dialog.config = config
        dialog.requested_tool = ''
        dialog.restart_language = False
        dialog.synonym_groups = config.synonym_groups
        dialog.disabled_synonym_groups = config.disabled_synonym_groups
        dialog.network_servers = config.network_servers
        dialog.network_not_this_nas = config.network_not_this_nas
        dialog.draft_program_states.clear()
        set_field_values(dialog, config)
        reload_pages(dialog, config)
    finally:
        dialog._dirty_ready = True
    dialog.update_dirty()
