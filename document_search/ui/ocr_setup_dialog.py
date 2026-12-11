"""Compatibility access to the single program-management surface."""


def OcrSetupDialog(window):
    dialog=window.programs_window()
    dialog.extra_components.table.setCurrentCell(dialog.extra_components.keys.index('tesseract'),0)
    return dialog
