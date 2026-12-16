"""Use the resettable layout.ini and retire only old kit widths/splitter sizes."""
from PySide6.QtCore import QSettings
from .layout_store import legacy_layout
from .kit import set_layout_settings


def initialize_layout(settings, *, legacy=None):
    set_layout_settings(settings)
    if settings.value('migrations/kit-layout-0399',False,type=bool):return
    legacy=legacy if legacy is not None else legacy_layout()
    for group in ('tables','splitters'):legacy.remove(group)
    legacy.sync()
    if legacy.status()==QSettings.Status.NoError:
        settings.setValue('migrations/kit-layout-0399',True);settings.sync()
