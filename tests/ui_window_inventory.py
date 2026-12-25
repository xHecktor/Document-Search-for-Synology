"""Static window inventory, including inherited dialogs and popup factories."""
import ast
from pathlib import Path

ROOTS={'QDialog','QMainWindow','QMessageBox','MessageDialog','QSplashScreen','WorkspaceDialog'}

def inventory(sources):
    trees={path:ast.parse(source) for path,source in sources.items()};known=set(ROOTS);found=set()
    for _ in range(len(trees)+1):
        before=len(known)
        for path,tree in trees.items():
            aliases={alias.asname or alias.name for node in ast.walk(tree) if isinstance(node,ast.ImportFrom) for alias in node.names if alias.name in known}
            constructors={alias.asname or alias.name for node in ast.walk(tree) if isinstance(node,ast.ImportFrom) for alias in node.names if alias.name in ROOTS}|ROOTS
            for node in ast.walk(tree):
                if isinstance(node,ast.ClassDef):
                    bases={base.id if isinstance(base,ast.Name) else base.attr if isinstance(base,ast.Attribute) else '' for base in node.bases}
                    own_title=any(isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute) and call.func.attr=='setWindowTitle' and isinstance(call.func.value,ast.Name) and call.func.value.id=='self' for call in ast.walk(node))
                    popup=any(isinstance(flag,ast.Attribute) and flag.attr=='Popup' for flag in ast.walk(node))
                    if bases&(known|aliases) or own_title or popup:known.add(node.name);found.add(path)
                elif isinstance(node,ast.Call):
                    name=node.func.id if isinstance(node.func,ast.Name) else node.func.attr if isinstance(node.func,ast.Attribute) else ''
                    if name in constructors:found.add(path)
        if len(known)==before:break
    return found

def window_modules(root):
    root=Path(root)
    return inventory({path.relative_to(root).as_posix():path.read_text(encoding='utf-8') for path in (root/'document_search').rglob('*.py') if not (root/'document_search/ui/kit') in path.parents})

# Frozen initial scope from be24e9b: existing modules may be removed, never added.
LEGACY_MODULES=frozenset(('document_search/ui/criteria_dialog.py', 'document_search/ui/dialogs.py', 'document_search/ui/download_history.py', 'document_search/ui/drive_controller.py', 'document_search/ui/field_dialog.py', 'document_search/ui/filter_picker.py', 'document_search/ui/keyboard_help.py', 'document_search/ui/license_information.py', 'document_search/ui/main/filters.py', 'document_search/ui/main/preview_control.py', 'document_search/ui/main_window.py', 'document_search/ui/mapping_dialog.py', 'document_search/ui/message_dialog.py', 'document_search/ui/nas_check_dialog.py', 'document_search/ui/nas_folder_dialog.py', 'document_search/ui/nas_query_dialog.py', 'document_search/ui/ocr_models_dialog.py', 'document_search/ui/pdf_audit_dialog.py', 'document_search/ui/pdf_audit_preview.py', 'document_search/ui/preview/toolbar.py', 'document_search/ui/results_status.py', 'document_search/ui/saved_search_dialog.py', 'document_search/ui/setup_extras_dialog.py', 'document_search/ui/storage_icons.py', 'document_search/ui/terms_dialog.py', 'document_search/ui/test_run_consent.py', 'document_search/ui/tool_updates.py', 'document_search/ui/transfers.py', 'document_search/ui/workspace_window.py'))

def acceptance_problems(registry,modules,root):
    root=Path(root).resolve();problems=[]
    if registry.get('schema')!=1:return ['Unbekanntes Fensterregister-Format.']
    entries=registry.get('windows',{})
    for path in sorted(set(entries)-set(modules)):problems.append(path+': veralteter Registereintrag')
    for path in sorted(modules):
        entry=entries.get(path)
        if not isinstance(entry,dict):problems.append(path+': picture pair or gallery acceptance is missing');continue
        existing=entry.get('existing_before_21f',False)
        if existing and path not in LEGACY_MODULES:problems.append(path+': the list of existing modules must not grow')
        proofs=entry.get('acceptance',[])
        if not proofs and not (existing and path in LEGACY_MODULES):problems.append(path+': picture pair or gallery acceptance is missing')
        for proof in proofs:
            if proof.get('kind')=='test_run':
                import json
                plan=(root/proof.get('plan','')).resolve()
                if not plan.is_relative_to(root/'tests/fixtures/test_plans') or not plan.is_file():problems.append(path+': test plan is missing');continue
                steps=json.loads(plan.read_text(encoding='utf-8')).get('steps',[])
                def matches(step):
                    return step.get('action') == proof.get('action', 'interface') and step.get('area') == proof.get('area')

                covered = {step.get('step') for step in steps if matches(step)}
                if proof.get('plan_steps'):
                    for number in proof['plan_steps']:
                        if type(number) is not int or not 1<=number<=len(steps) or not matches(steps[number-1]):
                            problems.append(path+': test-run steps are missing');break
                elif not proof.get('steps') or not set(proof['steps'])<=covered:problems.append(path+': test-run steps are missing')
                continue
            image=(root/proof.get('image','')).resolve()
            if not image.is_relative_to(root/'docs/screenshots') or not image.is_file():problems.append(path+': acceptance picture is missing');continue
            with image.open('rb') as stream:header=stream.read(24)
            if not header.startswith(b'\x89PNG\r\n\x1a\n'):problems.append(path+': acceptance picture is no PNG file')
            if proof.get('kind')=='pair':
                manifest=(root/proof.get('manifest','')).resolve()
                if not manifest.is_relative_to(root/'docs/screenshots') or not manifest.is_file():problems.append(path+': manifest of the picture pair is missing');continue
                import json
                records=json.loads(manifest.read_text(encoding='utf-8'))
                if not any((manifest.parent/row.get('pair','')).resolve()==image and row.get('synthetic') is True for row in records):problems.append(path+': the manifest does not mark the picture pair as synthetic')
            elif proof.get('kind')!='gallery':problems.append(path+': name a picture pair or gallery')
    return problems
