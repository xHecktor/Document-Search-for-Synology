"""Explicit references to optional dialogs, owned and constructed by the shell."""
from dataclasses import dataclass
from typing import Any


@dataclass
class Dialogs:
    nas_check_dialog: Any = None
    setup_assistant: Any = None
    session_trial_run: Any = None
    setup_programs: Any = None
    settings_dialog: Any = None
    cached_settings_dialog: Any = None
    update_dialog: Any = None
    pdf_audit_dialog: Any = None
    cached_pdf_audit_dialog: Any = None
    ocr_setup_dialog: Any = None


@dataclass
class DialogReply:
    value: Any = None

    def resolve(self,value):
        self.value=value
