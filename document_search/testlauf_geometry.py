"""Read-only window size sweeps, measured after layouts settle."""
from itertools import product
import re
from PySide6.QtGui import QTextDocument
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QWidget, QLabel, QScrollArea, QAbstractScrollArea, QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox, QAbstractItemView, QSplitter
from .testlauf_widgets import rect_data
from .ui.latency import testlauf_work
from .testlauf_window_metrics import window_metrics, assert_window_metrics


@testlauf_work()
def geometry_data(root):
    """Report unreachable clipping; content reachable by scrolling is intentional."""
    clipped=[];shortened=[];rectangles=[]
    def collapsed(widget):
        child = widget
        while child is not root:
            parent = child.parentWidget()
            if parent is None: break
            if isinstance(parent,QSplitter):
                index = parent.indexOf(child)
                if index >= 0 and parent.sizes()[index] <= getattr(parent,'MINIMUM',0): return True
            child = parent
        return False
    for widget in root.findChildren(QWidget):
        if not widget.isVisibleTo(root) or widget.isWindow() or collapsed(widget):continue
        if not isinstance(widget,(QLabel,QAbstractButton,QComboBox,QLineEdit,QAbstractSpinBox,QAbstractItemView)):continue
        parent=widget.parentWidget();internal=False;scroll=None
        while parent is not None and parent is not root:
            if isinstance(parent,(QComboBox,QAbstractSpinBox,QAbstractItemView)):
                internal=True;break
            if isinstance(parent,QScrollArea) and scroll is None:scroll=parent
            parent=parent.parentWidget()
        if internal:continue
        rectangle=widget.rect().translated(widget.mapTo(root,QPoint()))
        visible=root.rect().intersected(rectangle)
        viewport=scroll.viewport() if scroll else root
        bounds=viewport.rect().translated(viewport.mapTo(root,QPoint())) if scroll else root.rect()
        if not rectangle.intersects(bounds) or visible.isEmpty():continue
        name=widget.accessibleName() or widget.objectName() or type(widget).__name__
        text=widget.text() if isinstance(widget,(QLabel,QAbstractButton)) else widget.currentText() if isinstance(widget,QComboBox) else ''
        record=dict(name=name,text=text[:100],rechteck=rect_data(rectangle))
        overflow=rectangle.intersected(bounds)
        dx=rectangle.width()-overflow.width();dy=rectangle.height()-overflow.height()
        horizontal=bool(scroll and scroll.horizontalScrollBar().maximum()>0 and rectangle.width()<=scroll.widget().width())
        vertical=bool(scroll and scroll.verticalScrollBar().maximum()>0 and rectangle.height()<=scroll.widget().height())
        if dx>1 and not horizontal or dy>1 and not vertical:
            clipped.append(dict(record,pixel=dict(x=dx,y=dy)))
        if isinstance(widget,QLabel) and widget.text() and not widget.wordWrap() and not getattr(widget,'wrap',False) and not widget.property('elide') and not hasattr(widget,'full_text') and not widget.property('kit')=='path-label':
            rich=widget.textFormat()==Qt.TextFormat.RichText or widget.textFormat()==Qt.TextFormat.AutoText and re.search(r'</?(?:a|b|body|br|div|font|h[1-6]|html|i|li|p|pre|span|strong|table|tr|td|ul)\b',widget.text(),re.I)
            if rich:
                document=QTextDocument();document.setDefaultFont(widget.font());document.setDocumentMargin(0);document.setHtml(widget.text())
                needed=document.idealWidth()
            else:needed=max((widget.fontMetrics().horizontalAdvance(line) for line in widget.text().splitlines()),default=0)
            if needed>widget.contentsRect().width()+1:shortened.append(dict(record,pixel=round(needed-widget.contentsRect().width(),2)))
        rectangles.append((widget,rectangle,record))
    # Only siblings: unrelated nested layout containers are not painted controls.
    for i,(widget,rect,record) in enumerate(rectangles):
        for other,other_rect,other_record in rectangles[i+1:]:
            if widget.parentWidget() is not other.parentWidget():continue
            overlap=rect.intersected(other_rect)
            if overlap.width()>1 and overlap.height()>1:
                clipped.append(dict(record,ueberdeckt_von=other_record['name'],pixel=rect_data(overlap)))
    minimum=root.minimumSizeHint()
    return dict(**window_metrics(root),abgeschnitten=clipped,text_gekuerzt=shortened,
        bildlauf_waagerecht=any(area.horizontalScrollBar().isVisible() for area in root.findChildren(QAbstractScrollArea) if area.isVisibleTo(root)),
        mindestgroesse=dict(breite=minimum.width(),hoehe=minimum.height()))


# Opening times of the app (``ui.latency``) as report keys.
OPENING_NAMES={'build_ms':'aufbau_ms','first_picture_ms':'erstes_bild_ms','loading_ms':'nachladen_ms'}


def size_changes(measurement):
    return [dict(breite=size['width'],hoehe=size['height']) for size in measurement.sizes]


def opening_data(widget, step):
    from .ui.latency import opening_values
    values=opening_values(widget)
    if 'first_picture_ms' not in values:return None
    result=dict(oeffnen_ms=values['first_picture_ms'],**{OPENING_NAMES.get(key,key):value for key,value in values.items()})
    measurement=widget.__dict__.get('_open_measurement')
    if measurement:
        result['groessenwechsel']=size_changes(measurement)
        previous=measurement.initial_size if hasattr(measurement,'initial_size') else None
        changes=measurement.sizes
        widths=([previous[0]] if previous else [])+[size['width'] for size in changes]
        result['breitenwechsel']=sum(a!=b for a,b in zip(widths,widths[1:]))
    return result


def assert_opening(values, name, step):
    limit=step.get('hoechstens_ms')
    if limit is not None and values['oeffnen_ms']>limit:
        raise AssertionError(f'{name}: opening took {values["oeffnen_ms"]:.2f} ms, at most {limit} ms.')


class WindowSizeSteps:
    def window_size_step(self, step):
        w=self.window;name=step['fenster'];settings=None
        if name=='hauptfenster':dialog=w
        elif name=='einstellungen':dialog=settings=w.prepare_settings(step['seite'])
        elif name in ('speicherort','netzwerkfreigaben','laufwerkszuordnung'):
            settings=w.prepare_settings('storage')
            from .ui.mapping_dialog import MappingDialog
            from .ui.network_shares_dialog import NetworkSharesDialog
            dialog=NetworkSharesDialog(settings) if name=='netzwerkfreigaben' else MappingDialog(settings)
        elif name in ('ocr_sprachen','ocr_ablage','abbyy'):
            dialog=settings=w.prepare_settings('programs' if name=='abbyy' else 'processing')
            if name=='ocr_sprachen':settings.ocr_languages.button.setChecked(True)
            elif name=='abbyy':settings.extra_components.table.setCurrentCell(settings.extra_components.keys.index('abbyy'),0)
        elif name=='pdf_pruefung':dialog=w.open_pdf_audit()
        elif name=='ocr_sprachmodelle':
            settings=w.prepare_settings('programs');w.tool_updates.manage_languages('tesseract',parent=settings);dialog=w.tool_updates.models_dialog
        elif name=='nas_pruefung':w.open_nas_check();dialog=w.nas_check_dialog
        elif name=='aehnliche_begriffe':dialog=w.manage_related_terms()
        elif name=='uebertragungen':w.transfers.show();dialog=w.transfers.dialog
        elif name=='pdf_freigabe':
            from .pdf_audit.analyzer import PdfResult
            from .ui.ocr_decision import ocr_decision
            dialog=ocr_decision(w, unreadable=(1, 1), protected=(
                PdfResult('Beispiel.pdf','uncheckable',protection='password',encrypted=True,restricted=True,signed=True),
            ))
        elif name=='oeffnen_rueckfrage':
            from .ui.message_dialog import MessageDialog,StandardButton
            dialog=MessageDialog(w,'Herunterladen und öffnen?','Synthetische NAS-Datei. Herunterladen und öffnen?',StandardButton.Yes|StandardButton.No|StandardButton.Cancel,StandardButton.Cancel,
                captions={StandardButton.Yes:'Herunterladen und öffnen',StandardButton.No:'In File Station zeigen',StandardButton.Cancel:'Abbrechen'})
        elif name=='lizenzen':
            settings=w.prepare_settings('programs');settings.show_licenses();dialog=settings.license_information
        else:
            raise AssertionError('The checked window is not implemented for the size run: '+name)
        if settings:
            self.surface_dialogs.add(settings)
            if settings is not dialog:settings.show()
        if dialog is not w:self.surface_dialogs.add(dialog)
        dialog.show();original=dialog.size();original_geometry=dialog.saveGeometry();original_state=dialog.windowState();sizes=iter(list(product(step['breiten'],step['hoehen']))+([('maximiert','maximiert')] if step.get('maximiert') else []));state={};results=[]
        def ready():
            if w.jobs:return False
            if dialog.__dict__.get('_contents_error'):raise dialog._contents_error
            if dialog.__dict__.get('_build_complete') is False:return False
            if settings:
                key=settings.tabs.stack.currentWidget().property('pageKey')
                if key in settings._page_errors:raise settings._page_errors[key]
                if key not in settings._built_pages:return False
            if 'size' not in state:
                try:width,height=next(sizes)
                except StopIteration:
                    dialog.restoreGeometry(original_geometry);dialog.setWindowState(original_state)
                    if not dialog.isMaximized():dialog.resize(original)
                    if dialog is not w:dialog.reject();self.surface_dialogs.discard(dialog)
                    if settings:
                        settings.reject();self.surface_dialogs.discard(settings);w.finish_settings(settings,settings.result())
                    self.extra['groessen']=results
                    failures=[row for row in results if row['fehler']]
                    if failures:raise AssertionError(f'{name}: cut off or shortened controls at '+', '.join(f'{row["breite"]}×{row["hoehe"]}' for row in failures))
                    return True
                if width=='maximiert':dialog.showMaximized()
                else:dialog.showNormal();dialog.resize(width,height)
                state.update(size=(width,height),stable=None,turns=0)
                return False
            geometry=(dialog.width(),dialog.height(),dialog.layout().geometry().getRect())
            state['turns']+=1
            if state['stable']!=geometry:state['stable']=geometry;return False
            if state['turns']<3:return False
            width,height=state.pop('size');data=geometry_data(dialog)
            minimum=data['mindestgroesse'];above=width=='maximiert' or width>=minimum['breite'] and height>=minimum['hoehe']
            data.update(breite=width,hoehe=height,tatsaechlich=dict(breite=dialog.width(),hoehe=dialog.height()),
                bild=self.surface_picture(dialog,name,'-maximiert' if width=='maximiert' else f'-{width}x{height}'),
                fehler=bool(data['fremde_fenster'] or above and (data['abgeschnitten'] or data['text_gekuerzt']) or (dialog.isMaximized() or dialog.width()>=1200 and dialog.height()>=800) and data.get('oberer_leerraum',0)>24))
            results.append(data);self.extra['groessen']=results
            return False
        self.wait_for(ready,step.get('timeout_s',120))
