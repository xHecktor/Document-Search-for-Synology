"""User-requested PDF comparison; document images stay in the local laboratory."""
from datetime import datetime
from pathlib import Path
import sys
from .errors import ConfigurationError
from PySide6.QtCore import QObject


class PreviewProbeTexts(QObject):
    pass



def check_current(owner):
    from .ui.pdf_viewer import PdfViewer
    from .data_paths import laboratory
    from . import external
    from PySide6.QtCore import QUrl
    views=[view for view in owner.findChildren(PdfViewer) if view.isVisible() and view.pages] if owner else []
    if not views:return
    view=views[-1];data=getattr(view.document,'_sds_pdf_bytes',b'')
    if not data:return
    page=view.pageNavigator().currentPage()+1
    output=laboratory()/('vorschau-probe-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    def operation(cancelled):
        from .ocr.private_temp import private_directory
        from .tool_processes import run
        with private_directory(prefix='sds-preview-probe-') as folder:
            source=Path(folder)/'document.pdf';source.write_bytes(data)
            command=[sys.executable]
            if not getattr(sys,'frozen',False):command.append(str(Path(__file__).resolve().parents[1]/'main.py'))
            command+=['--preview-probe',str(source),'--seite',str(page),'--ausgabe',str(output)]
            code,_=run(command,cancelled,timeout=120)
            if code:raise ConfigurationError(lambda: PreviewProbeTexts.tr("Preview check failed. Open the log."))
        return output
    owner.drive.action('preview_probe',operation,lambda path:external.open_url(QUrl.fromLocalFile(str(path))))
