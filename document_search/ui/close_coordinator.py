"""Bounded shutdown with a process-level guard independent of Qt's event loop."""
import faulthandler
import os,threading,time
from pathlib import Path
from PySide6.QtCore import QObject,Signal
from .. import diagnostics
from .windows_shutdown_timer import WindowsExitTimer, process_api

READ_GRACE_S = 1.0  # Point 8a: how long reading tasks wait after their connection was closed


class CloseTexts(QObject):
    pass


def flush():
    for handler in diagnostics.LOGGER.handlers:
        handler.flush()

def force_exit(step):
    diagnostics.event('close_timeout', step=step)
    flush()
    if os.name == 'nt':
        # A blocked GUI thread can still hold Qt locks. Skip DLL detach
        # callbacks in the forced path, after writing the shutdown log.
        kernel = process_api()
        kernel.TerminateProcess(kernel.GetCurrentProcess(), 0)
    os._exit(0)

def step(name,operation):
    started=time.monotonic();outcome='ready'
    try:return operation()
    except Exception:
        outcome='error'
        from .exceptions import report
        import sys
        report(sys.exc_info()[1])
    finally:diagnostics.event('close_step',step=name,elapsed_ms=round((time.monotonic()-started)*1000,2),outcome=outcome)


def handle_window_close(window, event):
    from PySide6.QtCore import QThreadPool

    if getattr(window, '_close_ready', False):
        step('destroy_window', event.accept)
        window._close_coordinator.completed()
        return
    event.ignore()
    if getattr(window, '_close_coordinator', None) is not None:
        window.status.setText(CloseTexts.tr("Closing …"))
        window.status.show()
        return
    window.closing = True
    pools = [*window.findChildren(QThreadPool), window._tasks.photos_pool]
    audit = getattr(window, 'pdf_audit_dialog', None)
    worker = getattr(audit, 'worker', None)
    coordinator = window._close_coordinator = CloseCoordinator(
        window, pools, (worker,) if worker else (), log_directory=window.settings_store.path.parent / 'logs')
    diagnostics.event('app_close', cache_count=window.model.rowCount())
    if getattr(window, 'testlauf_active', False):
        runner = getattr(window, 'testlauf_runner', None)
        if runner is not None:
            step('testlauf', lambda: runner.window_close_requested(event))
    window.search_flow_part.related.cancel_source_reads()
    window.search_flow_part.paging.cancel_native_count()
    window.status.setText(CloseTexts.tr("Closing …"))
    window.status.show()
    step('save_settings', window.save_close_settings)
    window.network_location.stop()
    step('cancel_jobs', window.cancel_close_tasks)
    coordinator.start()


class CloseCoordinator(QObject):
    ready=Signal()
    def __init__(self,window,pools,threads=(),*,log_directory=None,office_stop=None,exit_process=force_exit):
        super().__init__(window);self.window=window;self.pools=tuple(pools);self.threads=tuple(threads);self.exit_process=exit_process
        self.trace_file = None
        self.exit_timer = None
        self.watchdog=threading.Timer(8,lambda:exit_process('total'));self.watchdog.daemon=True;self.watchdog.start()
        if log_directory is not None:
            self.arm_native_watchdog(log_directory / 'close-haenger.txt')
            if os.name == 'nt':
                try:
                    self.exit_timer = WindowsExitTimer()
                except OSError:
                    diagnostics.event('close_step', step='native_exit_timer', outcome='error')
        self.destroyed.connect(lambda *_: self.cancel_watchdogs())
        self.ready.connect(self.finish)
        self.office_stop=office_stop

    def arm_native_watchdog(self, path):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            trace = path.open('ab')
        except OSError:
            diagnostics.event('close_step', step='native_watchdog', outcome='error')
            return
        try:
            # This one-shot watchdog can run even if a native call holds the GIL.
            faulthandler.dump_traceback_later(12, exit=os.name != 'nt', file=trace)
        except (OSError, RuntimeError):
            trace.close()
            diagnostics.event('close_step', step='native_watchdog', outcome='error')
        else:
            self.trace_file = trace

    def cancel_watchdogs(self):
        self.watchdog.cancel()
        if self.exit_timer is not None:
            try:
                self.exit_timer.cancel()
            except OSError:
                diagnostics.event('close_step', step='native_exit_timer_cancel', outcome='error')
            else:
                self.exit_timer = None
        trace = self.trace_file
        if trace is None:
            return
        self.trace_file = None
        faulthandler.cancel_dump_traceback_later()
        trace.close()
        path = Path(trace.name)
        try:
            if path.stat().st_size == 0:
                path.unlink()
        except OSError:
            pass

    def start(self):
        threading.Thread(target=self.wait,name='shutdown',daemon=True).start()
    def wait(self):
        from ..preview.office_service import shutdown
        office=threading.Thread(target=self.office_stop or shutdown,name='office-shutdown',daemon=True)
        started=time.monotonic();office.start();office.join(2)
        if office.is_alive():diagnostics.event('close_timeout',step='office_service');flush()
        diagnostics.event('close_step',step='office_service',elapsed_ms=round((time.monotonic()-started)*1000,2))
        def wait_pools():
            # Abnahme L, Punkt 8a: alle Abbruchsignale sind gesetzt (``cancel_close_tasks``); offene
            # Lesezugriffe schließen ihre Verbindung sofort. Gewartet wird nur noch auf schreibende Vorgänge
            # (Downloads, Einstellungen, Office); kein hartes Beenden mehr wegen offener Lesezugriffe.
            # Die Wächter (8 s, 12 s, Windows 14 s) bleiben unverändert.
            from ..api.transport import abort_reads
            deadline=time.monotonic()+3
            aborted=abort_reads()
            read_deadline=time.monotonic()+READ_GRACE_S
            open_reads=0
            for pool in self.pools:
                from shiboken6 import isValid
                if isValid(pool) and not pool.waitForDone(max(0,int((read_deadline-time.monotonic())*1000))):
                    open_reads+=pool.activeThreadCount()
            diagnostics.event('close_step',step='reads',aborted=aborted,open_reads=open_reads,
                              elapsed_ms=round((time.monotonic()-read_deadline+READ_GRACE_S)*1000,2))
            for thread in self.threads:
                if thread and not thread.wait(max(0,int((deadline-time.monotonic())*1000))):return False
            while self.window.transfers.manager.busy:
                remaining=deadline-time.monotonic()
                if remaining<=0:return False
                threading.Event().wait(min(.01,remaining))
            service=self.window.service
            def close_session():
                from ..errors import SearchError

                config = self.window.config
                runtime = getattr(self.window, '_runtime', None)
                services = [service]
                logout = config.logout_on_exit and not self.window.demo
                if runtime is not None:
                    services.extend(runtime.account_services.values())
                    if logout:
                        services.extend(runtime.service_for_account(account.id) for account in config.accounts
                                        if account.id != config.account_id and account.id not in runtime.account_services)
                for current in {id(current): current for current in services}.values():  # gleich = derselbe
                    try:
                        if logout:
                            current.logout()
                    except (SearchError, OSError):
                        diagnostics.event('account_logout', state='error')
                    finally:
                        if hasattr(current, 'close'):
                            current.close()
                # Auftrag 44 N, Punkt 3: nach dem Abmelden alle gehaltenen Verbindungen schließen.
                from ..api.transport import close_connections
                diagnostics.event('close_step', step='connections', count=close_connections())
            cleanup=threading.Thread(target=lambda:step('session',close_session),name='session-shutdown',daemon=True)
            cleanup.start();cleanup.join(max(0,deadline-time.monotonic()))
            return not cleanup.is_alive()
        if not step('pools',wait_pools):self.exit_process('pools');return
        if office.is_alive():self.exit_process('office_service');return
        try:self.ready.emit()
        except RuntimeError:pass  # Parent destruction already cancelled the guards.
    def finish(self):
        self.window._close_ready=True;self.window.close()
    def completed(self):
        try:
            flush()
        finally:
            self.cancel_watchdogs()
