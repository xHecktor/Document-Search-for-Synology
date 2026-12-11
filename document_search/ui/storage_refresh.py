"""Refresh visible mapped Windows metadata on bounded workers, never in paint."""
from ..search.route_diagnostics import summarized_routes
from PySide6.QtCore import QObject,QTimer
from .selection_keeper import hit_identity
from .results_model import PATH_ROLE
from ..storage_status import mapping_evidence
from ..drive.paths import Availability


class StorageRefresh(QObject):
    def __init__(self,window):
        super().__init__(window)
        self.window=window;self.task=None
        self.cursor=0;self.candidate_key=None;self.last_snapshot_signature=None
        self.timer=QTimer(self);self.timer.setInterval(2000)
        self.timer.timeout.connect(self.refresh)
        import os
        if os.name=='nt' and not window.demo:self.timer.start()

    def refresh(self):
        w=self.window;service=w.service
        self.timer.setInterval(2000 if w.isActiveWindow() else 30000)
        if w.closing or self.task or not w.isVisible() or not getattr(service.resolver,'native_reader',None):return
        if w.tiles.mode.startswith('tiles_'):
            indexes=w.tiles.visible_indexes()
        else:
            first=max(0,w.table.rowAt(0))
            last=w.table.rowAt(w.table.viewport().height()-1)
            if last<first:last=min(w.proxy.rowCount()-1,first+w.table.viewport().height()//max(1,w.table.verticalHeader().defaultSectionSize())+2)
            indexes=[w.proxy.index(row,0) for row in range(first,min(last+1,first+200))]
        wanted=[]
        for index in indexes[:200]:
            path=index.data(PATH_ROLE);hit=index.data(256)
            if hit and hit.readable and (getattr(path,'drive_mapping',False) or mapping_evidence(service.resolver,hit)):
                wanted.append((hit,path))
        if not wanted:return
        generation=w.query_generation
        candidate_key=(id(service),generation,tuple(hit_identity(hit) for hit,path in wanted))
        if candidate_key!=self.candidate_key:self.cursor=0;self.candidate_key=candidate_key
        count=min(32,len(wanted))
        batch=[wanted[(self.cursor+n)%len(wanted)] for n in range(count)]
        self.cursor=(self.cursor+count)%len(wanted)
        log_directory=w.settings_store.path.parent/'logs'
        logging_enabled=w.config.diagnostic_logging
        @summarized_routes
        def run(cancelled):
            result=[]
            for hit,previous in batch:
                if cancelled.is_set():break
                fresh=service.resolver.resolve(hit.share_path,refresh=True)
                if fresh and fresh.is_local and fresh.content_available:
                    route=fresh
                elif previous and previous.availability==Availability.CACHED:
                    # This copy was validated on its existing I/O path. Cache
                    # creation/removal notifications replace it; never hash
                    # documents repeatedly merely for native status polling.
                    route=previous
                elif previous and previous.smb_verified and fresh and not fresh.is_local and fresh.path==previous.path:
                    route=previous  # Native polling must not undo a verified SMB route.
                elif fresh==previous:
                    route=previous
                else:
                    route=service.route(hit,cancelled)
                result.append((hit,previous,route))
            if logging_enabled and not cancelled.is_set():
                import json
                from ..storage_diagnostics import storage_snapshot,write_storage_snapshot
                snapshot=storage_snapshot([(hit,path) for hit,previous,path in result])
                signature=json.dumps(snapshot,sort_keys=True)
                if signature!=self.last_snapshot_signature and write_storage_snapshot(log_directory,snapshot):
                    self.last_snapshot_signature=signature
            return result
        def ready(rows):
            if w.service is not service or w.query_generation!=generation:return
            current={hit_identity(h):p for h,p in w.model.rows};changed=0
            for hit,previous,path in rows:
                # A file action or cache cleanup may have changed the route
                # while native I/O was running; keep that newer evidence.
                if hit_identity(hit) in current and current[hit_identity(hit)]==previous and previous!=path:
                    w.files.update_path(hit,path);changed+=1
            if changed:
                from ..diagnostics import event
                event('storage_metadata_changed',count=changed)
        self.start(run,ready)

    def start(self,operation,ready):
        # Completion can be delivered before action() returns (a fast worker
        # or nested Qt event processing). Connect before starting, and never
        # overwrite a completion with the returned, already finished task.
        pending=object();self.task=pending
        task=self.window.drive.action('storage_metadata_refresh',operation,ready,finished=lambda:setattr(self,'task',None))
        if self.task is pending:self.task=task
