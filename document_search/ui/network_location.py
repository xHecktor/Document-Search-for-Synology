"""Classify the NAS path from TCP connection setup after the window is visible."""
from datetime import datetime
import socket
from urllib.parse import urlsplit
from time import perf_counter

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtWidgets import QMenu
from PySide6.QtNetwork import QNetworkInformation, QNetworkInterface

from ..diagnostics import event
from ..formatting import number, time_text
from ..api.transport import nas_request_slots
from .kit import Hint, StatusButton, StatusLine, menu_row
from .workers import Task


class NetworkLocationTexts(QObject):
    pass


FIRST_HOME_MS = 25
TO_EXTERNAL_MS = 30
TO_HOME_MS = 20
SAMPLES = 5
QUIET_START_MS = 2000
CONFIRM_MS = 5000
MAX_EXTERNAL_DEFERRALS = 3


def measure_latency(url, cancelled, *, resolve=socket.getaddrinfo,
                    socket_factory=socket.socket, clock=perf_counter):
    """Smallest of five TCP connection setups to the configured DSM host.

    Waiting for the GIL or the scheduler only ever adds time, so the minimum is
    the value closest to the real network round trip. ``perf_counter``: unter
    Python 3.12/Windows löst ``monotonic`` nur 15,6 ms auf (Laptop 20.11.: 0, 15,
    16, 32 ms statt 6 bis 9 ms)."""
    if cancelled.is_set():
        return None
    parts = urlsplit(url)
    try:
        addresses = resolve(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    except OSError:
        return None
    samples = []
    for _ in range(SAMPLES):
        for family, kind, protocol, _, address in addresses:
            if cancelled.is_set():
                return None
            try:
                with socket_factory(family, kind, protocol) as connection:
                    connection.settimeout(2)
                    started = clock()
                    connection.connect(address)
                    elapsed = (clock() - started) * 1000
                samples.append(elapsed)
                break
            except OSError:
                continue
        else:
            return None
    return min(samples)


def measure_with_activity(url, cancelled, *, measure=measure_latency):
    slots = nas_request_slots(url)
    active_before, started_before = slots.snapshot()
    latency = measure(url, cancelled)
    active_after, started_after = slots.snapshot()
    return latency, bool(active_before or active_after or started_before != started_after)


def classify(latency, previous=None):
    """Home network or external, with hysteresis; ``None`` when unknown."""
    if latency is None or latency < 0:
        return None
    if previous is None:
        return latency <= FIRST_HOME_MS
    if previous:
        return latency <= TO_EXTERNAL_MS
    return latency < TO_HOME_MS


def is_home(latency, previous=None):
    return bool(classify(latency, previous))


class NetworkLocation(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.task = None
        self.interface_task = None
        self.service = None
        self.latency = None
        self.home = None
        self.quiet = False
        self.pending_high = {}
        self.external_deferrals = {}
        self.recheck = QTimer(self, interval=60_000)
        self.recheck.timeout.connect(self.probe)
        self.links = QTimer(self, interval=5000)
        self.links.timeout.connect(self.check_interfaces)
        self.retry = QTimer(self, singleShot=True, interval=CONFIRM_MS, timerType=Qt.TimerType.PreciseTimer)
        self.retry.timeout.connect(self.probe)
        self.addresses = None
        self.started = False
        self.measurements = {}
        self.button = StatusButton(text=NetworkLocationTexts.tr("Network location unknown"), parent=window)
        self.menu = QMenu(self.button)
        self.button.setMenu(self.menu)
        self.menu.aboutToShow.connect(self.populate_menu)

    @staticmethod
    def description(home):
        return ('ready', NetworkLocationTexts.tr("Home network")) if home is True else (
            ('warning', NetworkLocationTexts.tr("Remote")) if home is False else ('neutral', NetworkLocationTexts.tr("Network location unknown")))

    def nas_accounts(self):
        accounts = {}
        for account in self.window.config.with_account_settings().accounts:
            accounts.setdefault(account.dsm_url, []).append(account.name)
        return accounts

    def refresh_button(self):
        states = [self.measurements.get(url, (None, None, None))[0] for url in self.nas_accounts()]
        home = False if False in states else True if states and all(state is True for state in states) else None
        self.button.set_status(*self.description(home))

    def populate_menu(self):
        self.menu.clear()

        for url, accounts in self.nas_accounts().items():
            home, latency, stamp = self.measurements.get(url, (None, None, None))
            tone, text = self.description(home)
            menu_row(self.menu, StatusLine(tone, urlsplit(url).netloc, detail='· ' + text))
            timing = (NetworkLocationTexts.tr("%1 ms · measured %2")
                      .replace("%2", time_text(stamp)).replace("%1", number(latency, grouping=False))
                      if latency is not None and stamp is not None else NetworkLocationTexts.tr("No response time"))
            menu_row(self.menu, Hint(NetworkLocationTexts.tr("%1 · Accounts: %2")
                                     .replace("%2", ", ".join(accounts)).replace("%1", timing)))
            label = (NetworkLocationTexts.tr("Home network limits") if home else
                     NetworkLocationTexts.tr("Remote limits"))
            config = self.window.config
            preview = config.preview_online_mb if home else config.preview_online_external_mb
            opening = config.open_download_confirm_mb if home else config.open_online_external_mb
            unlimited = NetworkLocationTexts.tr("unlimited")
            size = NetworkLocationTexts.tr("%1 MB")
            preview_text = unlimited if preview is None else size.replace("%1", number(preview, None, grouping=False, trim=True))
            opening_text = unlimited if opening is None else size.replace("%1", number(opening, None, grouping=False, trim=True))
            limits = NetworkLocationTexts.tr("%1: online preview up to %2, open without confirmation up to %3")
            menu_row(self.menu, Hint(limits.replace("%3", opening_text).replace("%2", preview_text).replace("%1", label)))
            self.menu.addSeparator()
        self.menu.addAction(NetworkLocationTexts.tr("Measure network location again"), self.network_changed).setData("measure_network")
        self.menu.addAction(NetworkLocationTexts.tr("Size limits …"), lambda: self.window.edit_settings('files')).setData("size_limits")
        self.menu.addAction(NetworkLocationTexts.tr("Configure connection …"), lambda: self.window.edit_settings('connection')).setData("configure_connection")


    def start(self):
        if self.started or self.window.demo or self.window.closing:
            return
        self.started = True
        self.window.connection.state_changed.connect(self.connection_changed)
        if QNetworkInformation.loadDefaultBackend():
            network = QNetworkInformation.instance()
            network.reachabilityChanged.connect(self.network_changed)
            network.transportMediumChanged.connect(self.network_changed)
        self.check_interfaces()
        self.links.start()
        self.recheck.start()
        self.connection_changed(self.window.connection.presentation.state)
        # Erste Messung erst nach ruhigem Start: der Fensteraufbau hält sonst
        # den GIL und verlängert die gemessenen Verbindungszeiten.
        QTimer.singleShot(QUIET_START_MS, self, self.start_measuring)

    def start_measuring(self):
        self.quiet = True
        self.probe()

    @staticmethod
    def interface_addresses():
        return tuple(sorted(address.toString() for address in QNetworkInterface.allAddresses()
                            if not address.isLoopback() and not address.isLinkLocal()))

    def check_interfaces(self):
        window = self.window
        if self.interface_task is not None or window.closing:
            return
        window.request_id += 1
        read_addresses = self.interface_addresses
        task = Task(window.request_id, 'network_interfaces', lambda cancelled: read_addresses())
        self.interface_task = task
        task.signals.completed.connect(self.interfaces_completed)
        task.signals.finished.connect(self.interfaces_finished)
        window.pool.start(task, -1)

    def interfaces_completed(self, identifier, kind, addresses):
        task = self.interface_task
        if task is None or task.cancelled.is_set() or self.window.closing:
            return
        previous, self.addresses = self.addresses, addresses
        if previous is not None and addresses != previous:
            self.network_changed()

    def interfaces_finished(self, identifier):
        self.interface_task = None

    def stop(self):
        self.recheck.stop()
        self.links.stop()
        self.retry.stop()
        if self.task is not None:
            self.task.cancelled.set()
        if self.interface_task is not None:
            self.interface_task.cancelled.set()

    def set_latency(self, latency, *, measured=False):
        self.latency = latency
        self.home = classify(latency, self.home)
        service = self.window.service
        service.network_home = bool(self.home)
        self.window.connection.set_network_location(self.home)
        url = self.window.config.dsm_url
        if url:
            self.measurements[url] = (self.home, latency, datetime.now() if measured else None)
        self.refresh_button()

    def connection_changed(self, state, *_):
        if self.window.service is not self.service or state != 'connected':
            self.invalidate()
        if state == 'connected':
            self.probe()

    def network_changed(self, *_):
        self.measurements.clear()
        self.invalidate()
        self.probe()

    def invalidate(self):
        if self.task is not None:
            self.task.cancelled.set()
        self.home = None
        self.pending_high.clear()
        self.external_deferrals.clear()
        self.retry.stop()
        self.set_latency(None)

    def probe(self):
        window = self.window
        if (self.task is not None or self.retry.isActive() or window.closing or not window.isVisible() or not self.started
                or not self.quiet):
            return
        if not window.connection.presentation.connected:
            return
        service = window.service
        if not getattr(service, 'network_probe', False) or not service.config.dsm_url:
            return
        self.service = service
        window.request_id += 1
        url = service.config.dsm_url
        urls = tuple(dict.fromkeys((url, *self.nas_accounts())))

        def measure(cancelled):
            return {key: measure_with_activity(key, cancelled) for key in urls if not cancelled.is_set()}

        task = Task(window.request_id, 'network_location', measure)
        self.task = task
        task.signals.completed.connect(self.measurements_completed)
        task.signals.failed.connect(self.failed)
        task.signals.finished.connect(self.finished)
        window.pool.start(task)

    def measurements_completed(self, identifier, kind, results):
        if self.task is None or self.task.cancelled.is_set() or self.window.service is not self.service or self.window.closing:
            return
        url = self.service.config.dsm_url
        latency, active = results.get(url, (None, False))
        current_devices = self.nas_accounts()
        for peer, (elapsed, peer_active) in results.items():
            if peer != url and peer in current_devices:
                previous = self.measurements.get(peer, (None, None, None))[0]
                accepted, elapsed = self.confirm_measurement(peer, previous, elapsed, peer_active)
                if accepted:
                    self.measurements[peer] = (classify(elapsed, previous), elapsed, datetime.now())
        self.refresh_button()
        self.completed(identifier, kind, latency, requests_active=active)

    def defer_external(self, url, previous, latency, requests_active):
        attempts = self.external_deferrals.get(url, 0)
        if previous is True and classify(latency, previous) is False and requests_active and attempts < MAX_EXTERNAL_DEFERRALS:
            self.external_deferrals[url] = attempts + 1
            self.retry.start()
            event('network_location', latency_ms=round(latency, 1), confirm=True, attempt=attempts + 1)
            return True
        return False

    def confirm_measurement(self, url, previous, latency, requests_active, *, confirm_unknown=False):
        if self.defer_external(url, previous, latency, requests_active):
            return False, latency

        pending = self.pending_high.get(url)
        needs_confirmation = previous is True or (previous is None and confirm_unknown)
        if pending is None and needs_confirmation and classify(latency, previous) is False:
            self.pending_high[url] = latency
            event('network_location', latency_ms=round(latency, 1), confirm=True)
            self.retry.start()
            return False, latency

        self.pending_high.pop(url, None)
        self.external_deferrals.pop(url, None)
        if pending is not None and latency is not None:
            latency = min(latency, pending)
        return True, latency

    def completed(self, identifier, kind, latency, *, requests_active=False):
        if self.task is None or self.task.cancelled.is_set() or self.window.service is not self.service or self.window.closing:
            return
        accepted, latency = self.confirm_measurement(
            self.service.config.dsm_url, self.home, latency, requests_active, confirm_unknown=True)
        if not accepted:
            return
        self.set_latency(latency, measured=True)
        event('network_location', latency_ms=round(latency, 1) if latency is not None else None,
              home=bool(self.home))

    def failed(self, identifier, kind, text, expired):
        self.completed(identifier, kind, None)

    def finished(self, identifier):
        invalidated = self.task.cancelled.is_set()
        self.task = None
        if invalidated:
            self.probe()
