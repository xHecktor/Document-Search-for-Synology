"""Reuse a dialog's kit layout, showing its shell before incremental contents."""
from PySide6.QtCore import QObject, QTimer
from .kit import Hint


class DeferredTexts(QObject):
    pass


def loading_hint(parent):
    return Hint(DeferredTexts.tr("Checking …"),parent=parent)


class DeferredContents:
    _content_fields = frozenset()

    def start_contents(self, steps):
        self._content_steps=iter(steps);self._build_complete=False
        self._building_contents=False;self._contents_scheduled=False
        self._contents_error=None
        self._contents_hint=loading_hint(self)
        self.layout().addWidget(self._contents_hint)
        self.setEnabled(False)

    def __getattr__(self,name):
        if name in self._content_fields and '_content_steps' in self.__dict__ and not self._build_complete and not self._building_contents:
            self.finish_contents()
            if name in self.__dict__:return self.__dict__[name]
        raise AttributeError(name)

    def advance_contents(self):
        if self._contents_error:raise self._contents_error
        if self._build_complete:return True
        self._building_contents=True
        try:
            next(self._content_steps)
        except StopIteration:
            self._build_complete=True;self._contents_hint.hide();self.setEnabled(True)
            from .splitter_metrics import watch_splitters
            watch_splitters(self)
            measurement=self.__dict__.get('_open_measurement')
            if measurement:measurement.done('contents')
        except Exception as error:
            self._contents_error=error
            from ..diagnostics import failure
            failure('dialog_contents',error)
            self._contents_hint.setText(DeferredTexts.tr("The window could not be loaded. Check the diagnostic log."))
            self._contents_hint.set_tone('error');self.setEnabled(True)
            raise
        finally:self._building_contents=False
        return self._build_complete

    def finish_contents(self):
        while not self.advance_contents():pass

    def paintEvent(self,event):
        super().paintEvent(event)
        if not self._build_complete and not self._contents_scheduled:
            self._contents_scheduled=True;QTimer.singleShot(0,self,self.contents_tick)

    def contents_tick(self):
        if not self.isVisible():self._contents_scheduled=False;return
        if not self.advance_contents():QTimer.singleShot(0,self,self.contents_tick)
