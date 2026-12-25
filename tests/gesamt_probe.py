"""Throwaway diagnosis: one test-run plan with a stubbed service, without its real NAS steps."""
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
    from document_search import snapshot_isolation, test_run
    from document_search.auth.session import Session
    from document_search.config import settings
    real_run, real_make = test_run.run_cli, test_run.make_service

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
    test_run.run_cli, test_run.make_service = run_cli, make_service


def main(plan, report):
    from document_search import test_run_inprocess as t
    data = json.loads((ROOT / "tests/fixtures/test_plans" / plan).read_text(encoding="utf-8"))
    kept = [(n, s) for n, s in enumerate(data["steps"], 1) if "real" not in s["action"].split("_")]
    left = [n for n in range(1, len(data["steps"]) + 1) if n not in {k for k, _ in kept}]
    data["steps"] = [s for _, s in kept]
    try:
        from document_search.ui import layout_store  # noqa: F401
    except ImportError:  # the older version of the comparison
        from document_search import snapshot_isolation
        snapshot_isolation._layout_stores = lambda root: contextlib.nullcontext()
    ORIGINAL = t.OFFLINE_ACTIONS
    t.OFFLINE_ACTIONS = frozenset(s["action"] for _, s in kept)
    folder = Path(tempfile.mkdtemp()); file = folder / plan
    file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    if not all(s["action"] in ORIGINAL for _, s in kept):
        fake_account()
    code = t.run_plan(file, report, scale=os.environ.get("SDS_SCALE", "1"))
    result = Path(report) / "report.json"
    steps = json.loads(result.read_text(encoding="utf-8")) if result.is_file() else {}
    done = steps.get("steps", [])
    bad = 0
    if steps.get("error"): print("START", steps["error"])
    for (number, _), step in zip(kept, done):
        if step['action'] == 'start_input':
            v = step.get('values', {})
            print('PAUSEN', v.get('stall_over_100_ms'), 'max', v.get('gui_interval_max_ms'), json.dumps(v.get('gui_pauses')), json.dumps(v.get('start_diagnosis'), default=str)[:1500])
        if step.get("error"):
            bad += 1
            print(f"FEHLER Schritt {number} {step['action']}: {json.dumps(step['error'], ensure_ascii=False)[:700]}")
            print("   WERTE", json.dumps(step.get("values", {}), ensure_ascii=False, default=str)[:300])
    ms = sum(s.get("duration_ms", 0) or 0 for s in done)
    ok = not bad and len(done) >= len(kept) and not steps.get("error")
    print(f"ERGEBNIS {plan} {os.environ.get('QT_QPA_PLATFORM')} {'GRUEN' if ok else 'ROT'} "
          f"{len(done) - bad}/{len(kept)} ohne_echt={left} code={code} ms={ms:.0f}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    code = main(*sys.argv[1:3])
    sys.stdout.flush(); os._exit(code)
