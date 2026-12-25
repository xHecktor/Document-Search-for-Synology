"""Wrapping preview controls; QWidgetAction-compatible fixed widget ports."""
from ..kit import IconButton
from PySide6.QtCore import QObject, QSize,Signal,Slot,Qt,QPropertyAnimation,QPoint
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget, QWidgetAction, QHBoxLayout, QSizePolicy, QLabel
from ..flow_layout import FlowLayout



class WrapToolbarTexts(QObject):
    pass


class WrapToolbar(QWidget):
 resized=Signal(int)
 order_changed=Signal(list)
 customizing_changed=Signal(bool)
 def resizeEvent(self,event):super().resizeEvent(event);self.resized.emit(event.size().width())
 def __init__(self,parent=None):
  super().__init__(parent);self._actions=[];self._widgets={};self.flow=FlowLayout(self,spacing=6);self.flow.setSpacing(6);self.flow.setProperty('kitLayout',True);self.flow._button_reason=True
  self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
 def addWidget(self,widget):
  action=QWidgetAction(self);action.setDefaultWidget(widget);self._actions.append(action);self._widgets[action]=widget
  self.flow.addWidget(widget);action.changed.connect(self.sync_changed_action);return action
 def addAction(self,*args):
  callback=args[-1] if callable(args[-1]) else None
  values=args[:-1] if callback else args
  action=QAction(*values,self) if not isinstance(args[0],QAction) else args[0]
  if callback:action.triggered.connect(callback)
  if action not in self._actions:
   self._actions.append(action);button=IconButton('more',action.text() or WrapToolbarTexts.tr("Action"),self);button.setDefaultAction(action);self._widgets[action]=button;self.flow.addWidget(button)
  return action
 @Slot()
 def sync_changed_action(self):self.sync(self.sender())
 def sync(self,action):
  widget=self._widgets.get(action)
  if widget is not None:widget.setVisible(action.isVisible());self.flow.invalidate();self.updateGeometry()
 def actions(self):return list(self._actions)
 def widgetForAction(self,action):return self._widgets.get(action)
 def removeAction(self,action):
  if action in self._actions:self._actions.remove(action)
  widget=self._widgets.get(action)
  if widget is not None:widget.hide()
 def insertAction(self,before,action):
  if action in self._actions:self._actions.remove(action)
  self._actions.insert(self._actions.index(before) if before in self._actions else 0,action)
 def addSeparator(self):
  action=QAction(self);action.setSeparator(True);self._actions.append(action);return action
 def setMovable(self,value):pass
 def setFloatable(self,value):pass
 def setIconSize(self,value):pass
 def sizeHint(self):return self.flow.sizeHint()
 def minimumSizeHint(self):return QSize(160,32)
 def group(self,widgets,*,connected=False,plain_labels=()):
  from ..kit import ToolGroup
  from ..layout_items import delete_layout_item
  for widget in widgets:
   for index in range(self.flow.count()-1,-1,-1):
    if self.flow.itemAt(index).widget() is widget:delete_layout_item(self.flow.takeAt(index))
  if connected:
   host=ToolGroup([widget.text() if i in plain_labels else widget for i,widget in enumerate(widgets)],self)
   for old,new in zip(widgets,host.items):
    if old is new:continue
    index=host.row.indexOf(new)
    for action,widget in list(self._widgets.items()):
     if widget is old:
      self._widgets[action]=new;action.setDefaultWidget(new)
    new.setParent(host);host.row.insertWidget(index,new)
  else:
   host=QWidget(self);layout=QHBoxLayout(host);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0);layout.setProperty('kitLayout',True);layout._button_reason=True
   for widget in widgets:layout.addWidget(widget)
  self.flow.addWidget(host);return host

 def configure_groups(self,groups,order):
  self.drag_groups=groups;self.drag_order=list(order)
  if not hasattr(self,'customizing'):
   from PySide6.QtGui import QShortcut
   from ..shortcut_catalog import key
   self.customizing=False;self.drag_name=None;self.press_point=None
   self.drag_image=QLabel(self,Qt.WindowType.ToolTip);self.drag_image.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents);self.drag_image.hide();self.animations=[];self.drag_original=None
   self.finish_shortcut=QShortcut(key('escape'),self);self.finish_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut);self.finish_shortcut.activated.connect(lambda:self.set_customizing(False));self.finish_shortcut.setEnabled(False)
  for group in groups.values():
   group.installEventFilter(self)
   for child in group.findChildren(QWidget):child.installEventFilter(self)

 def set_customizing(self,active):
  self.customizing=bool(active);self.finish_shortcut.setEnabled(active);self.finish_drag(cancel=True)
  if active:self.setFocusPolicy(Qt.FocusPolicy.StrongFocus);self.setFocus()
  self.setCursor(Qt.CursorShape.OpenHandCursor if active else Qt.CursorShape.ArrowCursor)
  for group in self.drag_groups.values():group.set_active(active)
  self.flow.invalidate();self.updateGeometry()
  self.customizing_changed.emit(self.customizing)

 def focusNextPrevChild(self,forward):
  if getattr(self,'customizing',False):
   from PySide6.QtWidgets import QApplication
   visible=[self.drag_groups[name] for name in self.drag_order if self.drag_groups[name].isVisibleTo(self)]
   if visible:
    current=QApplication.focusWidget()
    index=next((i for i,frame in enumerate(visible) if current is frame or frame.isAncestorOf(current)), -1 if forward else 0)
    visible[(index+(1 if forward else -1))%len(visible)].setFocus(Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason)
    return True
  return super().focusNextPrevChild(forward)

 def keyPressEvent(self,event):
  from ..shortcut_catalog import matches
  if getattr(self,'customizing',False) and matches('escape',event):self.set_customizing(False);event.accept();return
  super().keyPressEvent(event)

 def target_at(self,point):
  visible=[name for name in self.drag_order if self.drag_groups[name].isVisibleTo(self)]
  for name in visible:
   rect=self.drag_groups[name].geometry()
   if point.y()<rect.bottom()+1 and (point.y()<rect.top() or point.x()<rect.center().x()):return name
  return None

 def drop_group(self,name,before):
  if not self.customizing or name not in self.drag_order or name==before:return
  order=[value for value in self.drag_order if value!=name]
  order.insert(order.index(before) if before in order else len(order),name)
  self.order_changed.emit(order);self.drag_order=order

 def preview_order(self,order):
  old={name:group.pos() for name,group in self.drag_groups.items()}
  for animation in self.animations:animation.stop()
  self.animations=[]
  while self.flow.count():self.flow.takeAt(0)
  for name in order:self.flow.addWidget(self.drag_groups[name])
  self.flow.setGeometry(self.contentsRect())
  for name,group in self.drag_groups.items():
   end=group.pos()
   if name==self.drag_name or end==old[name]:continue
   animation=QPropertyAnimation(group,b'pos',self);animation.setDuration(120)
   animation.setStartValue(old[name]);animation.setEndValue(end);animation.start();self.animations.append(animation)
  self.drag_order=list(order)

 def finish_drag(self,cancel=False):
  original=getattr(self,'drag_original',None)
  if original:
   if cancel:self.preview_order(original)
   else:self.order_changed.emit(list(self.drag_order))
  name=getattr(self,'drag_name',None)
  if name:self.drag_groups[name].set_lifted(bool(self.drag_groups[name].property("notApplicable")))
  if hasattr(self,'drag_image'):self.drag_image.hide()
  self.drag_original=None;self.drag_name=None;self.press_point=None

 def move_group(self,name,step):
  index=self.drag_order.index(name);target=max(0,min(len(self.drag_order)-1,index+step))
  order=list(self.drag_order);order.insert(target,order.pop(index));self.order_changed.emit(order);self.drag_groups[name].setFocus()

 def drag_to(self,point):
  from PySide6.QtWidgets import QApplication
  if not self.drag_original:
   if (point-self.press_point).manhattanLength()<QApplication.startDragDistance():return
   self.drag_original=list(self.drag_order)
   group=self.drag_groups[self.drag_name]
   self.drag_image.setPixmap(group.grab());self.drag_image.resize(group.size())
   group.set_lifted(True)
  self.drag_image.move(self.mapToGlobal(point)+QPoint(12,12));self.drag_image.show()
  target=self.target_at(point)
  if target!=self.drag_name:
   order=[value for value in self.drag_order if value!=self.drag_name]
   order.insert(order.index(target) if target in order else len(order),self.drag_name)
   if order!=self.drag_order:self.preview_order(order)

 def eventFilter(self,watched,event):
  from PySide6.QtCore import QEvent
  if (event.type() in (QEvent.Type.Destroy,QEvent.Type.ChildRemoved)
    or not getattr(self,'customizing',False)):return super().eventFilter(watched,event)
  name=next((key for key,group in self.drag_groups.items() if watched is group or group.isAncestorOf(watched)),None)
  if name is None:return super().eventFilter(watched,event)
  if event.type()==QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Tab,Qt.Key.Key_Backtab):
   self.focusNextPrevChild(event.key()!=Qt.Key.Key_Backtab and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier);return True
  if event.type()==QEvent.Type.KeyPress and event.modifiers() & Qt.KeyboardModifier.AltModifier and event.key() in (Qt.Key.Key_Left,Qt.Key.Key_Right):
   self.move_group(name,-1 if event.key()==Qt.Key.Key_Left else 1);return True
  if event.type()==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
   self.drag_name=name;self.press_point=watched.mapTo(self,event.position().toPoint());return True
  if event.type()==QEvent.Type.MouseMove and self.drag_name:
   self.drag_to(watched.mapTo(self,event.position().toPoint()))
   return True
  if event.type()==QEvent.Type.MouseButtonRelease and self.drag_name:
   self.finish_drag();return True
  return super().eventFilter(watched,event)
