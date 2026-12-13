"""Result selection and file commands with explicit service inputs."""
from ..theme import set_enabled
from ..result_merging import photo_companions, transfer_hits
from document_search import external
from ...formatting import file_size
from PySide6.QtCore import Qt, QModelIndex, QItemSelectionModel, QObject
from PySide6.QtWidgets import QApplication, QMenu, QWidget
from ...errors import SearchError
from dataclasses import dataclass
from typing import Any
from PySide6.QtCore import QObject,Signal
from .runtime import Runtime
from .tasks import TaskBus
from .dialogs import Dialogs
from .state import ResultState, LegacyServices, optional
from .requests import invoke



class ResultsTexts(QObject):
    pass


@dataclass
class ResultsControls:
    dialog_parent: QWidget
    layout_settings: Any
    model: Any
    preview_button: Any
    proxy: Any
    status: Any
    table: Any


class ResultsController(QObject):
    show_details_requested=Signal(object)
    edit_storage_settings_requested=Signal(object)
    open_pdf_audit_requested=Signal(object)
    request_full_preview_from_menu_requested=Signal(object)

    def __init__(self,runtime: Runtime,tasks: TaskBus,controls: ResultsControls,dialogs: Dialogs,services: LegacyServices,result_state: ResultState):
        super().__init__()
        self.runtime=runtime;self.tasks=tasks;self.controls=controls;self.dialogs=dialogs;self.services=services
        self.result_state=result_state
        controls.proxy.photoProjectionChanging.connect(self.remember_photo_selection)
        controls.proxy.photoProjectionChanged.connect(self.restore_photo_selection)

    def remember_photo_selection(self):
        proxy = self.controls.proxy
        table = self.controls.table
        current = proxy.mapToSource(table.currentIndex())
        self.photo_current = (current.row(), current.column()) if current.isValid() else None
        self.photo_selection = [proxy.mapToSource(index).row()
                                for index in table.selectionModel().selectedRows()]

    def restore_photo_selection(self):
        model = self.controls.model
        proxy = self.controls.proxy
        selection = self.controls.table.selectionModel()
        for row in self.photo_selection:
            index = proxy.mapFromSource(model.index(model.photo_primary.get(row, row), 0))
            if index.isValid():
                selection.select(index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        if self.photo_current is not None:
            row, column = self.photo_current
            index = proxy.mapFromSource(model.index(model.photo_primary.get(row, row), column))
            if index.isValid() and selection.currentIndex() != index:
                selection.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)



    @property
    def file_commands(self):
        from ..file_menu import FileCommands
        return FileCommands(self.selected_rows, self.open_selected, self.download_selected,
                            self.ocr_selected, self.copy_selection, self.file_information)

    def file_information(self):
        if len(self.selected_rows()) > 1:
            self.services.batch.information()
        else:
            self.controls.preview_button.setChecked(True)
            self.show_details()

    def show_details(self):
        return invoke(self.show_details_requested)

    def column_menu(self, position):
        menu = self.result_column_menu()
        menu.exec(self.controls.table.horizontalHeader().mapToGlobal(position))

    def result_column_menu(self, parent=None):
        menu = QMenu(parent if parent is not None else self.controls.dialog_parent)
        categories = {}
        for column, name in enumerate(self.controls.model.headers()):
            if column == self.controls.model.ACCOUNT_COLUMN and len(getattr(self.controls.model, 'accounts', ())) < 2:
                continue
            category = self.controls.model.column_category(column)
            if category not in categories:
                categories[category] = menu.addMenu(self.controls.model.category_caption(category))
            action = categories[category].addAction(name)
            action.setCheckable(True)
            action.setChecked(not self.controls.table.isColumnHidden(column))
            set_enabled(action, column != 0, ResultsTexts.tr("The file column always remains visible."))
            action.toggled.connect(lambda checked, c=column: self.set_result_column_visible(c, checked))
        menu.addSeparator()
        menu.addAction(ResultsTexts.tr("Reset column widths"),self.controls.table.reset_column_widths)
        menu.column_categories = categories
        menu.category_actions = menu.actions()
        return menu

    def set_result_column_visible(self, column, visible):
        self.controls.table.model().clear_splitter_cache()
        self.controls.table.setColumnHidden(column, not visible)

    def set_result_view(self, mode, *, save=True):
        from ..result_delegate import configure_result_delegates
        if isinstance(mode, bool):
            mode = 'snippets' if mode else 'compact'
        snippets = mode == 'snippets'
        configure_result_delegates(self.controls.table, snippets)
        line = self.controls.table.fontMetrics().lineSpacing()
        self.controls.table.verticalHeader().setDefaultSectionSize(max(46,line*3+12) if snippets else 32)
        if save:
            self.controls.layout_settings.setValue('snippets_view', snippets)
        self.services.tiles.set_mode(mode, save=save)

    def selected(self):
        index = self.controls.table.currentIndex()
        if not index.isValid():
            return (None, None)
        source = self.controls.proxy.mapToSource(index).siblingAtColumn(0)
        return (source.data(Qt.ItemDataRole.UserRole), source.data(int(Qt.ItemDataRole.UserRole) + 2))

    def selected_rows(self):
        # Teil W8: Beim Zurücksetzen der Liste kann eine gewählte Zeile schon keinen Treffer mehr tragen.
        rows = ((index.data(Qt.ItemDataRole.UserRole), index.data(int(Qt.ItemDataRole.UserRole) + 2))
                for index in sorted(self.controls.table.selectionModel().selectedRows(), key=lambda item: item.row()))
        return tuple(row for row in rows if row[0] is not None)

    def visible_rows(self):
        return tuple(((self.controls.proxy.index(row, 0).data(Qt.ItemDataRole.UserRole), self.controls.proxy.index(row, 0).data(int(Qt.ItemDataRole.UserRole) + 2)) for row in range(self.controls.proxy.rowCount()) if self.controls.proxy.index(row, 0).data(Qt.ItemDataRole.UserRole) is not None))

    def activate_selected(self, modifiers=None):
        modifiers = QApplication.keyboardModifiers() if modifiers is None else modifiers
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            action = 'browser'
        elif modifiers & Qt.KeyboardModifier.ControlModifier:
            action = 'open'
        else:
            action = 'browser' if self.runtime.config.doubleclick_browser and self.runtime.config.doubleclick_action == 'open' else self.runtime.config.doubleclick_action
        hit, _ = self.selected()
        if not hit:
            return
        from ...drive.browser import is_office
        if is_office(hit) or action == 'browser':
            self.services.drive.browser(hit)
        elif action == 'open' and len(self.selected_rows()) > 1:
            self.open_selected()
        elif action == 'download':
            self.download_selected()
        elif action == 'preview':
            self.controls.preview_button.setChecked(True)
            self.services.files.act(hit, 'preview')
        else:
            self.services.files.act(hit, action)

    def open_selected(self, containing_folder=False):
        rows = self.selected_rows()
        if len(rows) > 1:
            self.services.batch.start('folder' if containing_folder else 'open')
            return
        if not rows:
            return
        hit, path = rows[0]
        from ...drive.browser import is_office
        if is_office(hit) and (not containing_folder):
            self.services.drive.browser(hit)
        else:
            self.services.files.act(hit, 'folder' if containing_folder else 'open')

    def download_selected(self):
        rows = self.selected_rows()
        hits = transfer_hits(self.controls.model, rows)
        if len(hits) > 1:
            self.controls.dialog_parent.transfers.request(hits)
        elif hits:
            self.services.files.act(hits[0], 'download')

    def show_download_history(self, *, parent=None):
        from ..download_history import DownloadHistory
        parent = parent or self.controls.dialog_parent
        dialog = optional(self.result_state, 'download_history', None)
        if dialog is not None and dialog.parentWidget() is not parent:
            dialog.close()
            dialog = None
        if dialog is None:
            dialog = DownloadHistory(parent, runtime=self.runtime, model=self.controls.model, files=self.services.files, action=self.services.drive.action)
            self.result_state.download_history = dialog
            dialog.finished.connect(lambda *_: setattr(self.result_state, 'download_history', None))
            dialog.finished.connect(dialog.deleteLater)
        dialog.show()
        dialog.raise_()

    def copy_path(self):
        self.copy_selection('path')

    def copy_selection(self, kind):
        from ..preview.details import folder_path
        rows = self.selected_rows()
        if rows:
            values = [hit.name if kind == 'name' else folder_path(path.path if path else hit.share_path,hit.is_dir) if kind=='folder' else hit.share_path if kind == 'nas' else path.path if path else hit.share_path for hit, path in rows]
            QApplication.clipboard().setText('\n'.join(values))
            self.controls.status.setText(ResultsTexts.tr("%1 entries copied.").replace("%1", str(len(values))))

    def context_menu(self, position, view=None):
        view = view or self.controls.table
        index = view.indexAt(position)
        if not index.isValid():
            return
        if not self.controls.table.selectionModel().isRowSelected(index.row(), QModelIndex()):
            self.controls.table.setCurrentIndex(index)
        else:
            self.controls.table.selectionModel().setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
        hit, path = self.selected()
        menu = self.result_context_menu(hit, path)
        menu.exec(view.viewport().mapToGlobal(position))

    def result_context_menu(self, hit, path):
        from ...drive.browser import file_station_url, is_office
        from ..file_actions import browser_supported
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        menu = QMenu(self.controls.dialog_parent)
        menu.setToolTipsVisible(True)
        if hit is None:
            return menu
        multiple = len(self.selected_rows()) > 1
        from ..file_menu import populate
        populate(self.file_commands, menu, self.selected_rows() or ((hit, path),))
        menu.addSeparator()
        if not multiple:
            for raw, _ in photo_companions(self.controls.model, hit):
                menu.addAction(ResultsTexts.tr("Open DNG"), lambda checked=False, raw=raw: self.services.files.act(raw, 'open')).setData("open_dng")
                menu.addAction(ResultsTexts.tr("Download DNG"), lambda checked=False, raw=raw: self.services.files.act(raw, 'download')).setData("download_dng")
            if not hit.is_dir and (path is None or not path.content_available):
                size = file_size(hit.size)
                preview_action = menu.addAction(ResultsTexts.tr("Load preview (%1)").replace("%1", size), self.request_full_preview_from_menu)
                preview_action.setData("preview")
                set_enabled(preview_action, not self.runtime.demo or path is not None, ResultsTexts.tr("No usable preview is confirmed for this result."))
                try:
                    from ...preview.policy import preview_acquisition_limit
                    limit=preview_acquisition_limit(hit.name)
                    if hit.size is not None and hit.size > limit:
                        set_enabled(preview_action, False, ResultsTexts.tr("No usable preview is confirmed for this result."))
                        preview_action.setToolTip(ResultsTexts.tr("The file exceeds the technical preview limit."))
                except SearchError as error:
                    set_enabled(preview_action, False, ResultsTexts.tr("No usable preview is confirmed for this result."))
                    preview_action.setToolTip(str(error))
            browser = menu.addAction(ResultsTexts.tr("View in browser"), lambda: self.services.files.act(hit, 'local_browser'))
            browser.setObjectName('local_browser')
            set_enabled(browser, browser_supported(hit))
            if not browser_supported(hit):
                browser.setToolTip(ResultsTexts.tr("The browser cannot display this file type"))
        if multiple:
            menu.addAction(ResultsTexts.tr("Load previews for selection"), lambda: self.services.batch.start('preview'))
        if not multiple:
            item=menu.addAction(ResultsTexts.tr("Show in File Station"),lambda:self.services.drive.file_station(hit))
            item.setData("file_station")
            item.setObjectName('file_station')
            station_available=hit.source!='drive'
            set_enabled(item,station_available,ResultsTexts.tr("No File Station path is confirmed for this Drive result."))
            item.setToolTip(self.services.drive.browser_session_notice(ResultsTexts.tr("File Station"), hit) if station_available else ResultsTexts.tr("No File Station path is confirmed for this Drive result."))
            drive_action=menu.addAction(ResultsTexts.tr("Open in Synology Drive"),lambda:self.services.drive.browser(hit))
            drive_action.setData("drive")
            drive_action.setObjectName('drive_browser')
            drive_available=hit.source=='drive' or hit.share_path.startswith('/home/')
            set_enabled(drive_action,drive_available,ResultsTexts.tr("No Drive route is confirmed for this NAS folder."))
            drive_action.setToolTip(self.services.drive.browser_session_notice(ResultsTexts.tr("Synology Drive"), hit) if drive_available else ResultsTexts.tr("No Drive route is confirmed for this NAS folder."))
            if self.services.drive.can_open_photos(hit):
                photos_action = menu.addAction(ResultsTexts.tr("Open in Synology Photos"), lambda: self.services.drive.photos_browser(hit))
                photos_action.setData("open_photos")
                photos_action.setToolTip(ResultsTexts.tr("Sign in to Synology Photos in the browser first."))
            if hit.photo_coordinates:
                from ..photo_map import embedded_map_available, show_on_map

                if embedded_map_available():
                    menu.addAction(ResultsTexts.tr("Show on map"),
                                   lambda: show_on_map(self.controls.dialog_parent, hit.photo_coordinates))
            menu.addSeparator()
        if multiple:
            menu.addAction(ResultsTexts.tr("Clear selection"), self.controls.table.clearSelection)
        elif path is None:
            menu.addAction(ResultsTexts.tr("Check path mapping"), lambda: self.edit_storage_settings(getattr(hit, 'account_id', None)))
        menu.action_refs = menu.actions()
        return menu

    def ocr_selected(self, fallback=None):
        from ...ocr.entry import eligible
        rows = self.selected_rows() or ((fallback,) if fallback and fallback[0] else ())
        paths, smb, skipped = eligible(rows)
        if not paths:
            self.controls.status.setText(ResultsTexts.tr("For locally available PDFs only"))
            return
        dialog = optional(self.dialogs, 'pdf_audit_dialog', None)
        if dialog is not None and dialog.worker:
            self.controls.status.setText(ResultsTexts.tr("A PDF audit or OCR job is already running. Apply the selection when it finishes."))
            return
        dialog = self.open_pdf_audit()
        if dialog is not None:
            source_accounts = {}
            for hit, route in rows:
                if route is not None and route.path in paths:
                    source_accounts.setdefault(route.path, {
                        'account_id': hit.account_id or self.runtime.config.account_id,
                        'share_path': hit.share_path,
                    })
            dialog.accept_files(paths, smb=smb, skipped=skipped, source_accounts=source_accounts)

    def edit_storage_settings(self,*args,**kwargs):
        return invoke(self.edit_storage_settings_requested,*args,**kwargs)

    def open_pdf_audit(self,*args,**kwargs):
        return invoke(self.open_pdf_audit_requested,*args,**kwargs)

    def request_full_preview_from_menu(self,*args,**kwargs):
        return invoke(self.request_full_preview_from_menu_requested,*args,**kwargs)
