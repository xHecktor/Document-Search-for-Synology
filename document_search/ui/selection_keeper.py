"""Preserve exact hit identities across presentation resets during pagination."""
from PySide6.QtCore import QObject,QSignalBlocker,QItemSelectionModel


def hit_identity(hit):
    if hit.merged_identity:
        return *hit.result_key, ''
    return hit.source,hit.share_path,hit.doc_id


class SelectionKeeper(QObject):
    def __init__(self,window):
        super().__init__(window)
        self.window=window
        self.blocker=None
        self.wanted=set()
        self.current=None
        window.proxy.modelAboutToBeReset.connect(self.capture)
        window.proxy.presentationChanged.connect(self.restore)

    def capture(self):
        w=self.window
        self.wanted={hit_identity(h) for h,p in w.selected_rows()}
        hit,_=w.selected()
        self.current=hit_identity(hit) if hit else None
        self.blocker=QSignalBlocker(w.table.selectionModel())

    def restore(self):
        w=self.window
        selection=w.table.selectionModel()
        found={}
        for row,(hit,path) in enumerate(w.model.rows if self.wanted else ()):
            key=hit_identity(hit)
            if key in self.wanted:
                index=w.proxy.mapFromSource(w.model.index(row,0))
                if index.isValid():found[key]=index
        for index in found.values():
            selection.select(index,QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
        if found:
            index=found.get(self.current,next(iter(found.values())))
            selection.setCurrentIndex(index,QItemSelectionModel.SelectionFlag.NoUpdate)
        if hasattr(w,'activity'):
            w.activity.record('selection_restore',count=len(found),reason='presentation_reset')
        if self.blocker:self.blocker.unblock()
        self.blocker=None
        if self.wanted and not found:w.queue_preview()
        self.wanted=set()
