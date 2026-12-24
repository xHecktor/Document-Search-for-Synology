"""One middle-elision rule, keeping the drive/first folder and the filename."""
from pathlib import PureWindowsPath
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

def middle_path(value,metrics,width):
 value=str(value)
 if metrics.horizontalAdvance(value)<=width:return value
 separator='\\' if '\\' in value else '/';parts=value.split(separator)
 if len(parts)<3:return metrics.elidedText(value,Qt.TextElideMode.ElideMiddle,width)
 front=separator.join(parts[:2]);back=separator.join(parts[-2:]);candidate=front+separator+'…'+separator+back
 return candidate if metrics.horizontalAdvance(candidate)<=width else metrics.elidedText(candidate,Qt.TextElideMode.ElideMiddle,width)

class PathLabel(QLabel):
 def __init__(self,value='',parent=None):
  super().__init__(parent);self.full_path=str(value);self.setToolTip(self.full_path);self.setMinimumWidth(30);self.refresh()
 def setText(self,value):self.full_path=str(value);self.setToolTip(self.full_path);self.refresh()
 def refresh(self):super().setText(middle_path(self.full_path,self.fontMetrics(),max(30,self.width())))
 def resizeEvent(self,event):super().resizeEvent(event);self.refresh()
