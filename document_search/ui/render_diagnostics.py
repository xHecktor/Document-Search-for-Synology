"""Geometry-only PDF diagnostics; never document text, paths, or PDF bytes in logs."""
import json,time
from pathlib import Path
from PySide6.QtCore import QPointF,QRectF,Qt
from PySide6.QtGui import QPainter,QPen
from .kit import tokens

def aligned(rect,dpr):
 x,y=round(rect.x()*dpr)/dpr,round(rect.y()*dpr)/dpr
 return QRectF(x,y,round(rect.width()*dpr)/dpr,round(rect.height()*dpr)/dpr)

def snapshot(view):
 dpr=view.devicePixelRatioF();visible=QRectF(view.viewport().rect());offset=QPointF(view.horizontalScrollBar().value(),view.scroll_y());rows=[]
 for page,rect in enumerate(view.pages):
  target=aligned(rect.translated(-offset),dpr)
  if page not in view.displayed_pages() or not target.intersects(visible):continue
  overview=view.cache.get(view.overview_key(page));old=[key for key in view.cache if key[:2]==(view.generation,page) and key[4]>=0 and key[2:4]!=(round(target.width()*dpr),round(target.height()*dpr))]
  for near,_,key,clip,rectangle in view.tile_keys(page,target,visible,dpr):
   if near:continue
   image=view.cache.get(key);state='ziel' if image is not None else 'andere Zoomstufe' if old else 'Übersicht' if overview is not None else 'fehlt'
   if getattr(view,'whole_page_render',False):
    image=view.cache.get((key[0],page,key[2],key[3],-2,-2));state='ziel' if image is not None else state
   rows.append(dict(page=page+1,state=state,key=list(key),image=[image.width(),image.height()] if image is not None else None,rect=[round(value*dpr,3) for value in (rectangle.x(),rectangle.y(),rectangle.width(),rectangle.height())],points=[view.page_sizes[page].width(),view.page_sizes[page].height()]))
 return dict(dpr=dpr,zoom=view.zoomFactor(),running=len(view.pending),tiles=rows,tile_ms=list(getattr(view,'render_times',{}).values())[-40:],sharp_ms=getattr(view,'sharp_ms',None))

def paint_overlay(view,painter):
 data=snapshot(view);palette=tokens.palette(view);dpr=data['dpr']
 for tile in data['tiles']:
  painter.save();painter.setBrush(Qt.BrushStyle.NoBrush);painter.setPen(QPen(palette.color('ready' if tile['state']=='ziel' else 'warning' if tile['state']=='andere Zoomstufe' else 'error'),1));painter.drawRect(QRectF(*(value/dpr for value in tile['rect'])));painter.restore()
 ready=bool(data['tiles']) and all(row['state']=='ziel' for row in data['tiles'])
 if ready and view.sharp_ms is None:view.sharp_ms=round((time.perf_counter()-view.render_started)*1000,2)
 painter.save();painter.fillRect(QRectF(8,8,430,32),palette.color('card'));painter.setPen(palette.color('text'));painter.drawText(QRectF(16,8,414,32),Qt.AlignmentFlag.AlignVCenter,f"DPR {data['dpr']:g} · Zoom {data['zoom']:.2f} · {sum(row['state']=='ziel' for row in data['tiles'])}/{len(data['tiles'])} Zielkacheln · {data['running']} Aufträge");painter.restore()
 from .. import diagnostics
 diagnostics.event('pdf_render',reason=json.dumps(data,separators=(',',':')),count=data['running'])

def save_visible(view,directory):
 directory=Path(directory);directory.mkdir(parents=True,exist_ok=True);paths=[]
 for index,key in enumerate(snapshot(view)['tiles']):
  cache_key=tuple(key['key']);image=view.cache.get((*cache_key[:4],-2,-2) if view.whole_page_render else cache_key)
  if image is not None:
   path=directory/f'render-kachel-{index:03}.png'
   if not image.save(str(path)):raise OSError('Kachelbild konnte nicht gespeichert werden.')
   paths.append(path)
 path=directory/'render-vorschau.png'
 if not view.viewport().grab().save(str(path)):raise OSError('Vorschaubild konnte nicht gespeichert werden.')
 paths.append(path);(directory/'renderdiagnose.json').write_text(json.dumps(snapshot(view),indent=2)+'\n', encoding='utf-8');return paths
