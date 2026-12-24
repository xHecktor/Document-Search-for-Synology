"""Run test modules in fresh processes, retaining failures and time limits.

Teil O (Auftrag 42): Auswahl über Argumente (Dateiname, Pfad oder Muster),
``--jobs N|auto`` für parallele Prozesse, zeitkritische Module aus
``tests/seriell.txt`` danach einzeln, ``--slowest N`` für die langsamsten
Module. Ohne Argumente laufen alle Module wie bisher nacheinander.

``--shard K/N`` runs only part K of N. Modules are spread by the durations in
``tests/ci-dauer.txt`` (longest first onto the lightest part), so the CI can run
the parts as parallel jobs; together the N parts run every module exactly once.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import fnmatch
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[1]
MODULE_TIMEOUT = 300
MAX_AUTO_JOBS = 4
DEFAULT_DURATION = 5.0


def output_text(value):
    # TimeoutExpired can contain bytes even when run(text=True) was requested.
    return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value or ""


def print_output(stdout, stderr):
    for value in (stdout, stderr):
        text = output_text(value)
        if text:
            print(text, end="" if text.endswith("\n") else "\n", flush=True)


def test_environment(directory):
    environment = os.environ.copy()
    for variable, name in (("LOCALAPPDATA", "local"), ("XDG_CACHE_HOME", "cache"), ("XDG_DATA_HOME", "data")):
        path = directory / name
        path.mkdir()
        environment[variable] = str(path)
    if sys.platform == "win32" and environment.get("WINDIR"):
        environment.setdefault("QT_QPA_FONTDIR", str(Path(environment["WINDIR"]) / "Fonts"))
    return environment


def run_module(module, verbose, environment, *, capture=None):
    capture = (not verbose) if capture is None else capture
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts/run_tests.py")],
        cwd=ROOT,
        env=dict(environment, SDS_TEST_PATTERN=module.name, PYTHONIOENCODING="utf-8"),
        timeout=MODULE_TIMEOUT,
        capture_output=capture,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def print_measurements(result):
    """Measured times stay readable in the log although a passed module prints nothing else."""
    lines = (result.stdout or "").splitlines()
    print_output("".join(line + "\n" for line in lines if line.startswith("MEASURE ")), "")


def retry_failed(failed, modules, verbose, environment):
    """CI only: run each failed module once more; a pass marks it as unstable, not green.

    Windows runners on GitHub fail different Qt timing tests from run to run (release
    0.41.4: five different modules in three attempts). A real regression fails twice.
    """
    remaining = []
    by_name = {module.name: module for module in modules}
    for name, code in failed:
        result = None
        try:
            result = run_module(by_name[name], verbose, environment)
            passed = result.returncode == 0
        except subprocess.TimeoutExpired:
            passed = False
        if passed:
            print(f"wackelig {name}: beim zweiten Lauf bestanden", flush=True)
            print(f"::warning title=Wackeliger Test::{name} schlug fehl ({code}) und bestand beim zweiten Lauf", flush=True)
            print_measurements(result)
        else:
            remaining.append((name, code))
            print(f"FEHLER {name}: auch beim zweiten Lauf", flush=True)
            if result is not None and not verbose:
                print_output(result.stdout, result.stderr)
    return remaining


def jobs_value(text):
    if text == "auto":
        return max(1, min(MAX_AUTO_JOBS, os.cpu_count() or 1))
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("--jobs erwartet eine Zahl oder „auto“.") from None
    if value < 1:
        raise argparse.ArgumentTypeError("--jobs muss mindestens 1 sein.")
    return value


def parse_arguments(argv):
    parser = argparse.ArgumentParser(description="Testmodule in eigenen Prozessen ausführen.")
    parser.add_argument("modules", nargs="*", help="Dateiname, Pfad oder Muster (z. B. test_ui_kit*); ohne Angabe alle")
    parser.add_argument("--jobs", type=jobs_value, default=1, help="parallele Prozesse oder „auto“ (Kerne, höchstens 4)")
    parser.add_argument("--slowest", type=int, default=0, metavar="N", help="die N langsamsten Module mit Sekunden auflisten")
    parser.add_argument("--shard", type=shard_value, default=None, metavar="K/N", help="only part K of N (CI jobs)")
    return parser.parse_args(argv)


def shard_value(value):
    match = re.fullmatch(r"(\d+)/(\d+)", value.strip())
    if not match or not 1 <= int(match.group(1)) <= int(match.group(2)):
        raise argparse.ArgumentTypeError("--shard expects K/N with 1 <= K <= N.")
    return int(match.group(1)), int(match.group(2))


def known_durations(root):
    """Seconds per module name from ``tests/ci-dauer.txt`` (``name seconds``, ``#`` comment)."""
    durations = {}
    try:
        lines = (root / "tests/ci-dauer.txt").read_text(encoding="utf-8").splitlines()
    except OSError:
        return durations
    for line in lines:
        fields = line.split("#", 1)[0].split()
        if len(fields) == 2:
            try:
                durations[fields[0]] = float(fields[1])
            except ValueError:
                continue
    return durations


def shard_modules(modules, index, count, durations):
    """Part ``index`` (1-based) of ``count``: longest module first onto the lightest part."""
    loads = [[0.0, number, []] for number in range(count)]
    for module in sorted(modules, key=lambda item: (-durations.get(item.name, DEFAULT_DURATION), item.name)):
        lightest = min(loads, key=lambda load: (load[0], load[1]))
        lightest[0] += durations.get(module.name, DEFAULT_DURATION)
        lightest[2].append(module.name)
    chosen = set(loads[index - 1][2])
    return [module for module in modules if module.name in chosen]


def select_modules(available, requested):
    """Module zu den Angaben; unbekannte Angaben sind ein Fehler (``ValueError``)."""
    if not requested:
        return list(available)
    by_name = {module.name: module for module in available}
    chosen, unknown = {}, []
    for raw in requested:
        name = Path(raw.replace("\\", "/")).name
        if not any(char in name for char in "*?[") and not name.endswith(".py"):
            name += ".py"
        if any(char in name for char in "*?["):
            pattern = name if name.endswith(("*", ".py")) else name + ".py"
            matches = [module for module in available if fnmatch.fnmatch(module.name, pattern)]
        else:
            matches = [by_name[name]] if name in by_name else []
        if not matches:
            unknown.append(raw)
        for module in matches:
            chosen[module.name] = module
    if unknown:
        raise ValueError("Unbekannte Testmodule: " + ", ".join(unknown))
    return [module for module in available if module.name in chosen]


def serial_names(root):
    """Namen aus ``tests/seriell.txt`` (ein Modul je Zeile, Grund nach ``#``)."""
    path = root / "tests/seriell.txt"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    return {line.split("#", 1)[0].strip() for line in lines if line.split("#", 1)[0].strip()}


def execute(module, verbose, parallel, environment):
    """``(module, result|TimeoutExpired, seconds)``; parallel always captures."""
    started = time.perf_counter()
    try:
        result = run_module(module, verbose, environment, capture=True if parallel else None)
    except subprocess.TimeoutExpired as error:
        result = error
    return module, result, time.perf_counter() - started


def report(module, result, elapsed, verbose, parallel, failed):
    if verbose and parallel:
        print(f"=== {module.name} ===", flush=True)
        if isinstance(result, subprocess.TimeoutExpired):
            print_output(result.stdout, result.stderr)
        else:
            if result.stdout:
                print(result.stdout, end="" if result.stdout.endswith("\n") else "\n", flush=True)
            if result.stderr:
                print(result.stderr, end="" if result.stderr.endswith("\n") else "\n", file=sys.stderr, flush=True)
    if isinstance(result, subprocess.TimeoutExpired):
        failed.append((module.name, "timeout"))
        if not verbose:
            print(f"FEHLER {module.name}", flush=True)
            print_output(result.stdout, result.stderr)
            print(f"Zeitüberschreitung nach {result.timeout:g} s", flush=True)
    elif result.returncode:
        failed.append((module.name, result.returncode))
        if not verbose:
            print(f"FEHLER {module.name}", flush=True)
            print_output(result.stdout, result.stderr)
    elif not verbose:
        counts = re.findall(r"^Ran (\d+) tests?\b", result.stdout + "\n" + result.stderr, re.MULTILINE)
        count = counts[-1] if counts else "?"
        print(f"ok    {module.name}  ({elapsed:.1f} s, {count} Tests)", flush=True)
        # Numbers a module wants to show also when it passes (tests/test_measure_ui.py).
        print_measurements(result)
    if failed and failed[-1][0] == module.name and os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::error title=Testmodul fehlgeschlagen::{module.name}: {failed[-1][1]}", flush=True)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    arguments = parse_arguments(sys.argv[1:] if argv is None else argv)
    started = time.perf_counter()
    available = sorted((ROOT / "tests").glob("test*.py"))
    if not available:
        raise SystemExit("No test modules found")
    try:
        modules = select_modules(available, arguments.modules)
    except ValueError as error:
        print(error, file=sys.stderr, flush=True)
        return 2
    if arguments.shard:
        index, count = arguments.shard
        modules = shard_modules(modules, index, count, known_durations(ROOT))
        print(f"Part {index}/{count}: {len(modules)} modules", flush=True)
    with TemporaryDirectory(prefix="sds-tests-") as temporary:
        return run_modules(arguments, modules, started, test_environment(Path(temporary)))


def run_modules(arguments, modules, started, environment):
    failed, durations = [], {}
    verbose = os.environ.get("SDS_TEST_VERBOSE") == "1"
    if arguments.jobs > 1:
        serial = serial_names(ROOT)
        parallel_modules = [module for module in modules if module.name not in serial]
        serial_modules = [module for module in modules if module.name in serial]
        with ThreadPoolExecutor(max_workers=arguments.jobs) as pool:
            futures = [pool.submit(execute, module, verbose, True, environment) for module in parallel_modules]
            for future in as_completed(futures):
                module, result, elapsed = future.result()
                durations[module.name] = elapsed
                report(module, result, elapsed, verbose, True, failed)
    else:
        serial_modules = modules
    for module in serial_modules:
        if verbose:
            print(f"=== {module.name} ===", flush=True)
        module, result, elapsed = execute(module, verbose, False, environment)
        durations[module.name] = elapsed
        report(module, result, elapsed, verbose, False, failed)
    if failed and os.environ.get("GITHUB_ACTIONS") == "true":
        failed = retry_failed(failed, modules, verbose, environment)
    if os.environ.get("SDS_DURATIONS_FILE"):
        Path(os.environ["SDS_DURATIONS_FILE"]).write_text(
            "".join(f"{name} {seconds:.1f}\n" for name, seconds in sorted(durations.items())), encoding="utf-8")
    if arguments.slowest > 0:
        print(f"Langsamste Module ({min(arguments.slowest, len(durations))}):", flush=True)
        for name, seconds in sorted(durations.items(), key=lambda item: item[1], reverse=True)[:arguments.slowest]:
            print(f"  {seconds:7.1f} s  {name}", flush=True)
    print(f"Total duration: {time.perf_counter() - started:.1f} s", flush=True)
    print(f"Modules: {len(modules)}; failed: {failed}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
