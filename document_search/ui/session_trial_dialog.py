"""Historical measurement helpers; the unreachable trial windows were removed.

The measurement and connection-scope rules remain available for stored evidence
and diagnostics. No application entry point opens the former consent/run dialogs.
"""
import hashlib
from ..api_diagnostics.runner import DiagnosticRunner
from ..api_diagnostics.session_trial import trial
from ..api_diagnostics.values import UNKNOWN_VERSION

def measurement_operation(service,store,options):
    """Guard all preparation as well as the trial; cleanup also on exceptions."""
    manager = service.sessions()
    manager.trial_active = True
    def cleanup():
        manager.trial_active = False
    def operation(cancelled,progress):
        runner = DiagnosticRunner(service,cancelled,seconds=60)
        report = runner.run(("catalog","versions"))
        result = trial(service,cancelled,**{k:v for k,v in options.items() if k not in {"browser_observation","scenario"}},
                       progress=lambda value,total:progress(value,total,"session","observed"))
        result["browser_observation"],result["scenario"] = options["browser_observation"],options["scenario"]
        version = options["dsm_version"]
        if result["scenario"]:result["uncontaminated"] = False
        detected = report.get("dsm_version",UNKNOWN_VERSION)
        result["version_source"] = "api" if detected==version else "operator"
        if detected not in (UNKNOWN_VERSION,version):result["uncontaminated"] = False
        report["session_trial"],report["dsm_version"] = result,version
        store.save(report)
        return report
    return operation,cleanup


def local_scope(config):
    return hashlib.sha256((config.dsm_url + "\0" + config.username).encode()).hexdigest()
