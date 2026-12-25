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
        wanted=self.visible_mapped_hits()
        if not wanted:return
        generation=w.query_generation
        batch=self.next_batch(wanted,(id(service),generation,tuple(hit_identity(hit) for hit,path in wanted)))
        log_directory=w.settings_store.path.parent/'logs'
        logging_enabled=w.config.diagnostic_logging
        @summarized_routes
        def run(cancelled):
            result=[]
            for hit,previous in batch:
                if cancelled.is_set():break
                result.append((hit,previous,self.current_route(service,hit,previous,cancelled)))
            if logging_enabled and not cancelled.is_set():
                self.write_changed_snapshot(log_directory,result)
            return result
        def ready(rows):
            if w.service is service and w.query_generation==generation:self.apply(rows)
        self.start(run,ready)

    def visible_mapped_hits(self):
        """(hit, path) of the visible rows whose metadata Windows maintains."""
        w=self.window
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
            if hit and hit.readable and (getattr(path,'drive_mapping',False) or mapping_evidence(w.service.resolver,hit)):
                wanted.append((hit,path))
        return wanted

    def next_batch(self,wanted,candidate_key):
        """At most 32 rows; the next call continues behind them as long as the rows stay the same."""
        if candidate_key!=self.candidate_key:self.cursor=0;self.candidate_key=candidate_key
        count=min(32,len(wanted))
        batch=[wanted[(self.cursor+n)%len(wanted)] for n in range(count)]
        self.cursor=(self.cursor+count)%len(wanted)
        return batch

    @staticmethod
    def current_route(service,hit,previous,cancelled):
        """Runs on a worker."""
        fresh=service.resolver.resolve(hit.share_path,refresh=True)
        if fresh and fresh.is_local and fresh.content_available:
            return fresh
        if previous and previous.availability==Availability.CACHED:
            # This copy was validated on its existing I/O path. Cache
            # creation/removal notifications replace it; never hash
            # documents repeatedly merely for native status polling.
            return previous
        if previous and previous.smb_verified and fresh and not fresh.is_local and fresh.path==previous.path:
            return previous  # Native polling must not undo a verified SMB route.
        if fresh==previous:
            return previous
        return service.route(hit,cancelled)

    def write_changed_snapshot(self,log_directory,rows):
        """Runs on a worker."""
        import json
        from ..storage_diagnostics import storage_snapshot,write_storage_snapshot
        snapshot=storage_snapshot([(hit,path) for hit,previous,path in rows])
        signature=json.dumps(snapshot,sort_keys=True)
        if signature!=self.last_snapshot_signature and write_storage_snapshot(log_directory,snapshot):
            self.last_snapshot_signature=signature

    def apply(self,rows):
        w=self.window
        current={hit_identity(h):p for h,p in w.model.rows};changed=0
        for hit,previous,path in rows:
            # A file action or cache cleanup may have changed the route
            # while native I/O was running; keep that newer evidence.
            if hit_identity(hit) in current and current[hit_identity(hit)]==previous and previous!=path:
                w.files.update_path(hit,path);changed+=1
        if changed:
            from ..diagnostics import event
            event('storage_metadata_changed',count=changed)

    def start(self,operation,ready):
        # Completion can be delivered before action() returns (a fast worker
        # or nested Qt event processing). Connect before starting, and never
        # overwrite a completion with the returned, already finished task.
        pending=object();self.task=pending
        task=self.window.drive.action('storage_metadata_refresh',operation,ready,finished=lambda:setattr(self,'task',None))
        if self.task is pending:self.task=task
