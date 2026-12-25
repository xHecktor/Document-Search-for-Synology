"""Historical evidence helpers retained after the unused trial UI was removed."""
from pathlib import Path
import tempfile,threading,time,unittest
from unittest.mock import patch
from document_search.api_diagnostics import reports
from document_search.api_diagnostics.store import DiagnosticStore
from document_search.api_diagnostics.session_trial import evidence
from document_search.ui.session_trial_dialog import local_scope,measurement_operation
from tests.test_filter_validation import CategoryBackend,make_service

class MeasurementHelperTests(unittest.TestCase):
 def setUp(self):
  self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
  self.service=make_service(CategoryBackend());self.store=DiagnosticStore(Path(self.folder.name)/'runs.sqlite')
 def options(self,**changes):return dict(minutes=15,periodic=True,configured_timeout_minutes=5,dsm_version='7.3',browser_observation=0,scenario=0,**changes)
 def test_guard_covers_preparation_and_explicit_cleanup_after_error(self):
  manager=self.service.sessions();operation,cleanup=measurement_operation(self.service,self.store,self.options())
  self.assertTrue(manager.trial_active)
  def construct(*args,**kwargs):self.assertTrue(manager.trial_active);raise RuntimeError('synthetic')
  try:
   with patch('document_search.ui.session_trial_dialog.DiagnosticRunner',side_effect=construct):
    with self.assertRaises(RuntimeError):operation(threading.Event(),lambda *args:None)
  finally:cleanup()
  self.assertFalse(manager.trial_active);self.assertEqual(self.store.history(),[])
 def run_measurement(self,*,detected='7.3',scenario=0):
  options=self.options();options['scenario']=scenario
  report=dict(reports.new_report(scope=local_scope(self.service.config)),dsm_version=detected)
  measured=dict(mode='periodic',duration_minutes=15,elapsed_seconds=900,probes=3,configured_timeout_minutes=5,dsm_version='7.3',process_id='synthetic',auth_generation=1,timestamp=time.time(),outcome='valid',uncontaminated=True)
  operation,cleanup=measurement_operation(self.service,self.store,options)
  try:
   with patch('document_search.ui.session_trial_dialog.DiagnosticRunner') as runner,patch('document_search.ui.session_trial_dialog.trial',return_value=measured) as trial:
    runner.return_value.run.return_value=report
    result=operation(threading.Event(),lambda *args:None)
    self.assertTrue(self.service.sessions().trial_active);self.assertTrue(trial.call_args.kwargs['periodic']);self.assertEqual(trial.call_args.kwargs['configured_timeout_minutes'],5)
    return result
  finally:cleanup()
 def test_measurement_records_local_context_without_reauthentication(self):
  original=self.service.vault().session();report=self.run_measurement()
  self.assertTrue(report['session_trial']['uncontaminated']);self.assertEqual(report['session_trial']['version_source'],'api');self.assertEqual(len(self.store.history()),1)
  self.assertFalse(self.service.sessions().trial_active);self.assertEqual(self.service.vault().session(),original)
 def test_version_or_scenario_change_invalidates_the_observation(self):
  self.assertFalse(self.run_measurement(detected='7.4')['session_trial']['uncontaminated'])
  self.assertFalse(self.run_measurement(scenario=1)['session_trial']['uncontaminated'])
 def test_evidence_requires_complete_scoped_pair(self):
  scope=local_scope(self.service.config)
  control=dict(mode='idle',outcome='expired',dsm_code=106,duration_minutes=15,elapsed_seconds=900,configured_timeout_minutes=15,dsm_version='7.3',timestamp=time.time(),uncontaminated=True,process_id='synthetic',auth_generation=1)
  idle=dict(reports.new_report(scope=scope),session_trial=control,dsm_version='7.3')
  periodic=dict(reports.new_report(scope=scope),session_trial=dict(control,mode='periodic',outcome='valid',probes=3,auth_generation=2),dsm_version='7.3')
  self.assertTrue(evidence([idle,periodic],scope)['periodic_survived'])
  self.assertFalse(evidence([idle,dict(periodic,session_trial=dict(periodic['session_trial'],elapsed_seconds=60))],scope))
  self.assertFalse(evidence([dict(idle,scope=None),dict(periodic,scope=None)],scope))

class LocalContextTests(unittest.TestCase):
    def test_confirmed_unknown_different_and_cross_application_contexts(self):
        from document_search.api_diagnostics.store import compare
        a=reports.new_report(scope="a"*64)
        self.assertTrue(reports.compatible(a,dict(a)))
        self.assertIn("checks_added",compare(a,dict(a)))
        for b in (dict(a,scope=None),dict(a,scope=""),dict(a,scope="b"*64),dict(a,scope=[]),
                  dict(a,application="synology_drive"),dict(a,check_type="filters")):
            self.assertFalse(reports.compatible(a,b))
            with self.assertRaises(ValueError):compare(a,b)
        unknown=dict(a,scope=None)
        self.assertFalse(reports.compatible(unknown,dict(unknown)))
        with self.assertRaises(ValueError):compare(unknown,dict(unknown))

    def test_export_import_discards_claimed_scope_and_keeps_existing_local_details(self):
        from document_search.api_diagnostics.store import DiagnosticStore
        with tempfile.TemporaryDirectory() as folder:
            store=DiagnosticStore(Path(folder)/"runs.sqlite")
            original=reports.new_report(scope="a"*64)
            store.save(dict(original,local_detail={"schema":"kept"}))
            path=Path(folder)/"export.json";reports.write_report(original,path)
            exported=reports.load_report(path)
            self.assertIsNone(exported["scope"])
            self.assertFalse(store.import_report(exported))
            self.assertEqual(store.history()[0]["local_detail"],{"schema":"kept"})
            forged=dict(original,id="b"*32)
            self.assertTrue(store.import_report(forged))
            imported=next(r for r in store.history() if r["id"]==forged["id"])
            self.assertIsNone(imported["scope"])
            self.assertFalse(reports.compatible(original,imported))


if __name__ == "__main__":
    unittest.main()
