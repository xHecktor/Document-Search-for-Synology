"""Synology Photos in the main search: start, result, state and index refresh (part of ``SearchPaging``)."""
from PySide6.QtCore import QObject

from ... import diagnostics
from ...photos.query import applicable_to
from ..workers import Task


class PhotosSearchTexts(QObject):
    pass


class PhotosSearch:
    """Expects ``runtime``, ``tasks``, ``search_progress``, ``controls``, ``photos_generations``,
    ``refresh_facets`` and ``update_load_controls``."""

    def set_photos_outcome(self, code, message=""):
        self.search_progress.photos_outcome = code
        if not message:
            message = {
                "": "",
                "running": PhotosSearchTexts.tr("in progress"),
                "unavailable": PhotosSearchTexts.tr("not available"),
                "canceled": PhotosSearchTexts.tr("canceled"),
                "complete": PhotosSearchTexts.tr("complete"),
                "empty": PhotosSearchTexts.tr("No matching photos in accessible areas."),
                "failed": PhotosSearchTexts.tr("Loading failed"),
            }[code]
        self.search_progress.photos_status = message

    def photos_result_outcome(self, result):
        from ...photos.api import photo_notice_code

        if result.complete:
            self.set_photos_outcome("complete" if result.rows else "empty")
            return

        notices = {
            "unavailable": PhotosSearchTexts.tr("Synology Photos is unavailable here. Check the installation and Photos version."),
            "permission": PhotosSearchTexts.tr("This account lacks read permission for the Photos area."),
            "session": PhotosSearchTexts.tr("Sign in to DSM again for Synology Photos."),
            "failed": PhotosSearchTexts.tr("Could not read Synology Photos."),
        }
        details = " ".join(dict.fromkeys(notices[photo_notice_code(error)] for error in result.errors))
        self.set_photos_outcome("incomplete", PhotosSearchTexts.tr("incomplete · %1").replace(
            "%1", details or PhotosSearchTexts.tr("Result limit reached.")))

    def start_photos(self, query):
        if not applicable_to(query):
            return
        scopes = getattr(self.runtime, 'photos_accounts', None)
        accounts = scopes() if scopes is not None else ()
        if not accounts:
            if query.photos:
                self.set_photos_outcome('unavailable')
            return
        self.tasks.request_id += 1
        self.search_progress.photos_id = self.tasks.request_id
        self.set_photos_outcome('running')
        # Remember the generation per job; a result of the current search is
        # accepted even if the job number was lost on the way.
        self.photos_generations[self.tasks.request_id] = self.search_progress.query_generation
        def search(event):
            from ...photos.search import photos_across_accounts
            return photos_across_accounts(accounts, query, event)

        task = Task(self.tasks.request_id, 'photos_search', search)
        self.tasks.start_photos_task(task)

    def photos_current(self, identifier):
        """Does a Photos result belong to the displayed search?"""
        generation = self.photos_generations.pop(identifier, None)
        if identifier == self.search_progress.photos_id:
            return True
        running = self.tasks.jobs.get(self.search_progress.photos_id)
        return (self.search_progress.photos_id is None or running is None or running.cancelled.is_set()) and (
            generation is not None and generation == self.search_progress.query_generation)

    def settle_photos_status(self):
        """"In progress" only while a Photos job of the search is running."""
        progress = self.search_progress
        running = self.tasks.jobs.get(progress.photos_id) if progress.photos_id is not None else None
        if progress.photos_outcome == 'running' and (running is None or running.cancelled.is_set()):
            progress.photos_id = None
            self.set_photos_outcome('canceled')

    def photos_completed(self, identifier, value):
        current = self.photos_current(identifier)
        diagnostics.event('photos_result', count=len(value.rows), complete=bool(value.complete),
                          errors=len(value.errors), outcome='applied' if current else 'stale')
        if not current:
            self.settle_photos_status()
            self.update_load_controls()
            return
        self.search_progress.photos_id = None
        self.photos_result_outcome(value)
        from ...photos.api import PhotosUnavailable
        query = self.search_progress.query_filters
        if (not value.rows and value.errors and all(isinstance(error, PhotosUnavailable) for error in value.errors)
                and query is not None and not query.photos):
            self.set_photos_outcome('')
        if value.complete:
            self.refresh_photo_indexes()
        if value.rows:
            self.controls.model.append_rows(value.rows)
            self.refresh_facets(coalesce=True)
        self.update_load_controls()

    def refresh_photo_indexes(self, *, existing_only=False):
        from ...errors import SearchError, UserCancelled

        if self.tasks.closing or any(task.kind == 'photos_index' for task in self.tasks.jobs.values()):
            return
        scope = getattr(self.runtime, 'photos_accounts', None)
        accounts = scope() if scope is not None else ()
        if existing_only:
            accounts = tuple((account, service) for account, service in accounts
                             if getattr(service, 'has_photo_indexes', lambda: False)())
        if not accounts:
            return

        def run(event):
            for _, service in accounts:
                if event.is_set():
                    return
                refresh = getattr(service, 'refresh_photo_indexes', None)
                if refresh is not None:
                    try:
                        refresh(event)
                    except UserCancelled:
                        return
                    except (SearchError, OSError):
                        continue

        self.tasks.request_id += 1
        task = Task(self.tasks.request_id, 'photos_index', run)
        self.tasks.connect_task(task)
        self.tasks.photos_pool.start(task, -1)
