"""Read-only setup measurements, with transient credentials reduced to booleans."""
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QLabel
from .ui.kit import Form,TextField,Button,CheckBox
from .testlauf_widgets import rect_data


# Names of the setup evidence -> names in the report.
EVIDENCE_NAMES = {'connected': 'verbindung', 'connection_failed': 'verbindungsfehler', 'signed_in': 'anmeldung',
                  'sign_in_failed': 'anmeldefehler', 'mappings': 'zuordnungen', 'programs': 'programme',
                  'installed': 'vorhanden', 'selected': 'ausgewaehlt', 'failed': 'fehler'}


def evidence_report(evidence):
    if not isinstance(evidence, dict):
        return evidence
    return {EVIDENCE_NAMES.get(key, key): evidence_report(value) for key, value in evidence.items()}


def setup_data(dialog):
    from .ui.setup_assistant import STEP_KEYS
    from .ui.kit.views import STEP_OPTIONAL_ROLE
    from PySide6.QtCore import Qt
    current=dialog.stack.currentIndex();page=dialog.stack.currentWidget();fields=[];buttons=[];rows=[];clipped=[]
    for form in page.findChildren(Form):
        for entry in form.rows:
            field=entry.field
            if not field.isVisible():continue
            name=entry.label.text();rectangle=field.rect().translated(field.mapTo(dialog,QPoint()))
            if isinstance(field,TextField):
                value=('gesetzt ja' if field.text() else 'gesetzt nein') if field in (dialog.credentials.password,dialog.credentials.otp) else field.text()
            elif isinstance(field,CheckBox):value=field.isChecked()
            elif hasattr(field,'word'):value=field.word.text()+' '+field.detail.text()
            else:continue
            fields.append(dict(name=name,wert=value,rechteck=rect_data(rectangle)))
            rows.append((name,rectangle))
            if rectangle.right()>dialog.width() or rectangle.bottom()>dialog.height():clipped.append(name)
    for button in dialog.findChildren(Button):
        if button.isVisible():buttons.append(dict(text=button.text(),aktiv=button.isEnabled(),sperrgrund=button.toolTip() if not button.isEnabled() else '',rechteck=rect_data(button.rect().translated(button.mapTo(dialog,QPoint())))))
    overlaps=[(a,b) for i,(a,r) in enumerate(rows) for b,s in rows[i+1:] if r.intersects(s)]
    names = dict(connection='Verbindung', login='Anmeldung', storage='Speicherorte', programs='Programme', finish='Fertig')
    states = {names[key]: dialog.navigation.state(i) for i, key in enumerate(STEP_KEYS)}
    evidence = dialog.step_evidence()
    programs = evidence['programs'].values()
    checks = {
        'Verbindung': (evidence['connected'], evidence['connection_failed']),
        'Anmeldung': (evidence['signed_in'], evidence['sign_in_failed']),
        'Speicherorte': ('ready' in evidence['mappings'], 'error' in evidence['mappings']),
        'Programme': (any(program['installed'] for program in programs),
                      any(program['failed'] for program in programs)),
        'Fertig': (evidence['connected'] and evidence['signed_in'], False),
    }
    for name, (done, warning) in checks.items():
        if states[name] != ('warnung' if warning else 'fertig' if done else 'offen'):
            raise AssertionError(f'The step state for {name} does not match the app state.')
    return dict(schritt=current+1,geometrie=rect_data(dialog.geometry()),modal=dialog.isModal(),
                schritt_zustaende=states,zustandsgrundlage=evidence_report(evidence),
                schritte=[dict(text=dialog.navigation.item(i).text(),erledigt=dialog.navigation.state(i) == 'fertig',optional=bool(dialog.navigation.item(i).data(STEP_OPTIONAL_ROLE)),anklickbar=bool(dialog.navigation.item(i).flags()&Qt.ItemFlag.ItemIsEnabled)) for i in range(5)],
                felder=fields,knoepfe=buttons,programme=[dict(name=key,zustand=dialog.program_status[key].word.text(),vorausgewaehlt=box.isChecked(), installationskaestchen=not box.isHidden()) for key,box in dialog.boxes.items()] if current==3 else [],
                texte=[label.text() for label in page.findChildren(QLabel) if label.isVisible()],
                ueberlappung=overlaps,abgeschnitten=clipped,
                bildlauf=dict(senkrecht=page.verticalScrollBar().isVisible(),waagerecht=page.horizontalScrollBar().isVisible()))
