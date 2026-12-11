"""Ordinary-widget construction of a controller, without the composition root."""
from dataclasses import fields
import inspect
from types import SimpleNamespace
from unittest.mock import Mock
from PySide6.QtWidgets import QApplication,QWidget,QLabel,QToolButton
from document_search.config.settings import Config
from document_search.ui.main.runtime import Runtime
from document_search.ui.main.tasks import TaskBus
from document_search.ui.main.dialogs import Dialogs
from document_search.ui.main import state
from document_search.ui.main.tools import ToolState


def part(controller,controls):
    app=QApplication.instance() or QApplication([])
    parent=QWidget()
    values={field.name:Mock(name=field.name) for field in fields(controls)}
    values.update(dialog_parent=parent,status=QLabel(parent))
    if 'filters' in values:
        from document_search.ui.related_terms_panel import RelatedTermsPanel
        values['filters'].related_panel=RelatedTermsPanel(parent)
    if 'saved_button' in values:values['saved_button']=QToolButton(parent)
    values['model']=Mock(rows=[],labels={}) if 'model' in values else None
    values={name:value for name,value in values.items() if name in {f.name for f in fields(controls)}}
    runtime=Runtime(Config(),None,Mock(),None)
    tasks=TaskBus(Mock());services=state.LegacyServices()
    parameters={'runtime':runtime,'tasks':tasks,'controls':controls(**values),'dialogs':Dialogs(),'services':services}
    for name in inspect.signature(controller).parameters:
        if name in parameters:continue
        if name == 'context':
            from document_search.ui.main.search_context import SearchContext
            parameters[name] = SearchContext(runtime,tasks,parameters['dialogs'],services,state.FilterState(),state.QueryState(),state.SearchProgress(),state.PreviewState(),ToolState())
            continue
        cls={'filter_state':state.FilterState,'query_state':state.QueryState,'preview_state':state.PreviewState,'search_progress':state.SearchProgress,'result_state':state.ResultState,'tool_state':ToolState}[name]
        parameters[name]=cls()
    instance=controller(**{k:v for k,v in parameters.items() if k in inspect.signature(controller).parameters})
    instance._test_app=app
    return instance,parent


def composition(case):
    from tests.test_ui import UiTests
    fixture=UiTests();fixture.app=QApplication.instance() or QApplication([]);fixture.setUp()
    case.addCleanup(fixture.tearDown)
    return fixture.window
