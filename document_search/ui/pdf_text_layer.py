"""Shared page text and read-only AcroForm values in Qt page coordinates."""
import io
from PySide6.QtCore import QRectF
from PySide6.QtGui import QPolygonF


def load_form_fields(document,data):
    document._sds_form_fields={}
    try:
        from pypdf import PdfReader
        reader=PdfReader(io.BytesIO(data),strict=False)
        if reader.is_encrypted:return
        for number,page in enumerate(reader.pages):
            fields=[];box=page.cropbox;width=float(box.width);height=float(box.height)
            rotation=int(page.get('/Rotate',0))%360
            for ref in list(page.get('/Annots',()))[:10000]:
                annotation=ref.get_object()
                if annotation.get('/Subtype')!='/Widget' or '/Rect' not in annotation:continue
                value=annotation.get('/V');parent=annotation.get('/Parent')
                for _ in range(8):
                    if value is not None or parent is None:break
                    parent=parent.get_object();value=parent.get('/V');parent=parent.get('/Parent')
                if value is None or str(value) in {'','/Off'}:continue
                text=str(value)[:4096].lstrip('/')
                x1,y1,x2,y2=map(float,annotation['/Rect'])
                x=x1-float(box.left);y=height-(y2-float(box.bottom));w=x2-x1;h=y2-y1
                if rotation==90:rect=QRectF(height-y-h,x,h,w)
                elif rotation==180:rect=QRectF(width-x-w,height-y-h,w,h)
                elif rotation==270:rect=QRectF(y,width-x-w,h,w)
                else:rect=QRectF(x,y,w,h)
                fields.append((text,rect))
            document._sds_form_fields[number]=tuple(fields)
    except Exception:
        # Qt can still preview a PDF whose optional form metadata is unsupported.
        document._sds_form_fields={}


def form_fields(document,page):return getattr(document,'_sds_form_fields',{}).get(page,())


def page_text(document,page):
    """Keep Qt's reading order and insert form values at their page position."""
    import re
    text=document.getAllText(page).text();fields=form_fields(document,page)
    if not fields:return text.strip()
    lines=[];offset=0;previous=0
    for match in re.finditer(r'[^\r\n]+',text):
        offset+=len(text[previous:match.start()].encode('utf-16-le'))//2
        count=len(match[0].encode('utf-16-le'))//2
        rect=document.getSelectionAtIndex(page,offset,count).boundingRectangle()
        lines.append((match[0],rect));offset+=count;previous=match.end()
    inserts={}
    for value,rect in sorted(fields,key=lambda field:(field[1].top(),field[1].left())):
        target=next((index for index,(_,line) in enumerate(lines) if line.top()>=rect.top()-2 and line.right()>=rect.left() and line.left()<=rect.right()),len(lines))
        if lines and rect.bottom()<min(line.top() for _,line in lines):target=0
        inserts.setdefault(target,[]).append(value)
    result=[]
    for index in range(len(lines)+1):
        result.extend(inserts.get(index,()))
        if index<len(lines):result.append(lines[index][0])
    return '\n'.join(result).strip()


def text_layer(document,page):
    return (*tuple(document.getAllText(page).bounds()),*(QPolygonF(rect) for value,rect in form_fields(document,page)))


def paint_form_values(painter,document,page):
    from PySide6.QtCore import Qt
    painter.save();painter.setPen(Qt.GlobalColor.black)
    for value,rect in form_fields(document,page):painter.drawText(rect,value)
    painter.restore()
