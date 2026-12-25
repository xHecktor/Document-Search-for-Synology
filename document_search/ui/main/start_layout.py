"""Size and layout of the main window at the start: stored values, otherwise what fits the screen."""
from dataclasses import replace

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication


class StartLayout:
    """Part of ``MainWindow``."""

    def _restore_layout(self, config, settings_store, layout_settings, initial_screen_area):
        """Size, stored layout and preview position; returns (wide screen, preview visible,
        window geometry restored)."""
        screen = QApplication.primaryScreen()
        available = initial_screen_area if initial_screen_area is not None else (screen.availableGeometry() if screen else None)
        wide_screen = bool(available and available.width() >= 1500)
        self.resize(
            min(1440, int(available.width() * 0.9)) if available else 1440,
            min(900, int(available.height() * 0.9)) if available else 900,
        )
        self._default_window_size = self.size()
        self.preview_position_actions = {}
        self.pool.setMaxThreadCount(4)
        self.reauth_pending = False
        self.layout_settings = layout_settings if layout_settings is not None else QSettings(
            str(settings_store.path.with_name("layout.ini")), QSettings.Format.IniFormat
        )
        from ..layout_migration import initialize_layout
        initialize_layout(self.layout_settings)
        self.config=replace(self.config,directories_first=self.layout_settings.value('directories_first',config.directories_first,type=bool))
        self.service.config=self.config
        geometry = self.layout_settings.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        default_position, default_visible = self.initial_preview_layout(self.width(), self.height())
        self.preview_position = self.layout_settings.value("preview_position", config.preview_default if config.preview_default != "auto" else default_position)
        if self.preview_position not in {"bottom", "right"}:
            self.preview_position = default_position
        preview_visible = self.layout_settings.value("preview_visible", default_visible, type=bool)
        self._initial_preview_pending = True
        self._initial_preview_position_auto = config.preview_default == "auto" and not self.layout_settings.contains("preview_position")
        self._initial_preview_visibility_auto = not self.layout_settings.contains("preview_visible")
        self._initial_preview_position = self.preview_position
        self._initial_preview_visible = preview_visible
        self.compact_controls = self.width() < 1100
        return wide_screen, preview_visible, bool(geometry)

    def finish_initial_preview_layout(self):
        screen=QApplication.primaryScreen();available=screen.availableGeometry() if screen else None
        constrained=(available is not None and (self.width()>available.width() or self.height()>available.height())
                     and self.width()<=max(self._default_window_size.width(),self.minimumSizeHint().width()))
        if (not self.layout_settings.contains('geometry')
                and (self.size() == getattr(self,'_first_mapped_size',None) or constrained)):
            self.status_footer.arrange()
            self.layout().activate()
            self.resize(self._default_window_size)
        position, visible = self.initial_preview_layout(self.width(), self.height())
        if (self._initial_preview_position_auto
                and not self.layout_settings.contains("preview_position")
                and self.preview_position == self._initial_preview_position):
            self.set_preview_position(position)
        if (self._initial_preview_visibility_auto
                and self.preview_button.isChecked() == self._initial_preview_visible):
            self.preview_button.setChecked(visible)
        if not self.layout_settings.contains('splitters/workspace_view/workspace_widgets/view.splitter'):
            self.splitter.setSizes([240,max(240,self.splitter.width()-246)])
        if not self.layout_settings.contains('splitters/workspace_view/workspace_widgets/view.right_splitter') and self.preview_position=='right':
            self.right_splitter.setSizes([max(120,self.right_splitter.width()-646),640])

    @staticmethod
    def initial_preview_layout(width, height):
        """The three-column workspace exists before the first result arrives."""
        return 'right',width>=1100
