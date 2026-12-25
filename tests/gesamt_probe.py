"""Throwaway diagnosis: one Testlauf plan with a stubbed service, without its real NAS steps."""
import contextlib, json, os, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@contextlib.contextmanager
def loopback_only():
    """Some steps talk to their own server on this computer; everything else stays refused."""
    import socket
    names = ("create_connection", "getaddrinfo")
    saved = {name: getattr(socket, name) for name in names}
    connect, connect_ex = socket.socket.connect, socket.socket.connect_ex
    local = {"127.0.0.1", "localhost", "::1"}
    sources = {"www.openthesaurus.de", "raw.githubusercontent.com"}

    def resolve(*args, **kwargs):
        if args[0] not in local | sources:
            raise ConnectionRefusedError("No network in this run")
        found = saved["getaddrinfo"](*args, **kwargs)
        local.update(row[4][0] for row in found)
        return found

    def guard(real, host):
        def call(*args, **kwargs):
            if host(args) not in local:
                raise ConnectionRefusedError("No network in this run")
            return real(*args, **kwargs)
        return call
    socket.getaddrinfo = resolve
    socket.socket.connect = guard(connect, lambda a: a[1][0])
    socket.socket.connect_ex = guard(connect_ex, lambda a: a[1][0])
    try:
        yield
    finally:
        for name in names:
            setattr(socket, name, saved[name])
        del socket.socket.connect, socket.socket.connect_ex


def fake_account():
    """An invented account and session; the network stays refused by run_plan."""
    import time
    from dataclasses import replace
    from document_search import snapshot_isolation, testlauf
    from document_search.auth.session import Session
    from document_search.config import settings
    real_run, real_make = testlauf.run_cli, testlauf.make_service

    def run_cli(app, config, *args, **kwargs):
        office = os.environ.get("SDS_OFFICE", "")
        if office:
            from document_search.search.related_terms import Thesaurus
            Thesaurus.for_installation(args[0].path.with_name("OpenThesaurus.txt"), config).download()
        config = replace(config, office_executable=office, dsm_url="https://nas.example.invalid:5001", username="muster", spelling_enabled=True)
        return real_run(app, config, *args, **kwargs)

    def make_service(*args, **kwargs):
        service = real_make(*args, **kwargs)
        session = Session("erfundene-sitzung", time.time() + 36000)

        class Vault:
            def session(self, *args, **kwargs):
                return session

            def __getattr__(self, name):
                return lambda *args, **kwargs: None
        stored = Vault()
        service.vault = lambda *args, **kwargs: stored
        manager = service.sessions()
        manager.state = "connected"

        def check_session(*args, **kwargs):
            manager.state = "connected"
            return True
        service.check_session = check_session
        return service
    snapshot_isolation._no_network = loopback_only
    testlauf.run_cli, testlauf.make_service = run_cli, make_service


def times():
    """Print the log of the map and of the work in the background with times."""
    import subprocess, threading, time
    from document_search import diagnostics
    real, begin = diagnostics.event, time.monotonic()
    names = ("photo_map_load", "process_start", "audit", "settings_preload", "wordlist", "vocabulary", "open_")

    def event(event_name, **values):
        if event_name.startswith(names) or str(values.get("kind")).startswith(names) or event_name == "ui_stall" and values.get("elapsed_ms", 0) > 400:
            text = {k: str(v)[:70] for k, v in values.items()}
            print(f"LOG {time.monotonic() - begin:7.2f} {event_name} {text}", flush=True)
        return real(event_name, **values)
    diagnostics.event = event

    def watch():
        command = "while(1){$c=(Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor -Filter \"Name='_Total'\").PercentProcessorTime; $d=(Get-CimInstance Win32_PerfFormattedData_PerfDisk_PhysicalDisk -Filter \"Name='_Total'\"); $p=(Get-CimInstance Win32_PerfFormattedData_PerfProc_Process | ? {$_.Name -notin 'Idle','_Total' -and $_.PercentProcessorTime -gt 15} | % {$_.Name+'='+$_.PercentProcessorTime}) -join ' '; \"cpu=$c disk=$($d.PercentDiskTime) q=$($d.CurrentDiskQueueLength) $p\"; Start-Sleep -Milliseconds 300}"
        process = subprocess.Popen(["powershell", "-NoProfile", "-Command", command], stdout=subprocess.PIPE, text=True, creationflags=0x08000000)
        for line in process.stdout:
            print(f"LOG {time.monotonic() - begin:7.2f} {line.strip()}", flush=True)
    threading.Thread(target=watch, daemon=True).start()


def main(plan, report):
    times()
    from document_search import testlauf_inprocess as t
    data = json.loads((ROOT / "tests/fixtures/pruefplaene" / plan).read_text(encoding="utf-8"))
    kept = [(n, s) for n, s in enumerate(data["schritte"], 1) if "echt" not in s["aktion"].split("_")]
    left = [n for n in range(1, len(data["schritte"]) + 1) if n not in {k for k, _ in kept}]
    data["schritte"] = [s for _, s in kept]
    try:
        from document_search.ui import layout_store  # noqa: F401
    except ImportError:  # the older version of the comparison
        from document_search import snapshot_isolation
        snapshot_isolation._layout_stores = lambda root: contextlib.nullcontext()
    ORIGINAL = t.OFFLINE_ACTIONS
    t.OFFLINE_ACTIONS = frozenset(s["aktion"] for _, s in kept)
    folder = Path(tempfile.mkdtemp()); file = folder / plan
    file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    if not all(s["aktion"] in ORIGINAL for _, s in kept):
        fake_account()
    code = t.run_plan(file, report, scale=os.environ.get("SDS_SCALE", "1"))
    result = Path(report) / "bericht.json"
    steps = json.loads(result.read_text(encoding="utf-8")) if result.is_file() else {}
    done = steps.get("schritte", [])
    bad = 0
    if steps.get("fehler"): print("START", steps["fehler"])
    for (number, _), step in zip(kept, done):
        if step.get("fehler"):
            bad += 1
            print(f"FEHLER Schritt {number} {step['aktion']}: {json.dumps(step['fehler'], ensure_ascii=False)[:700]}")
            print("   WERTE", json.dumps(step.get("messwerte", {}), ensure_ascii=False, default=str)[:2500])
    ms = sum(s.get("dauer_ms", 0) or 0 for s in done)
    ok = not bad and len(done) >= len(kept) and not steps.get("fehler")
    print(f"ERGEBNIS {plan} {os.environ.get('QT_QPA_PLATFORM')} {'GRUEN' if ok else 'ROT'} "
          f"{len(done) - bad}/{len(kept)} ohne_echt={left} code={code} ms={ms:.0f}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    code = main(*sys.argv[1:3])
    sys.stdout.flush(); os._exit(code)
