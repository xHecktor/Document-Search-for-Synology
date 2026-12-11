import unittest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from document_search.ui.message_dialog import MessageBox,MessageDialog,StandardButton

class MessageTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_question_returns_the_clicked_standard_button(self):
  observed=[]
  def choose():
   dialog=self.app.activeModalWidget();observed.extend((isinstance(dialog,MessageDialog),dialog.buttons[StandardButton.No].isDefault()));dialog.buttons[StandardButton.Yes].click()
  QTimer.singleShot(0,choose)
  self.assertEqual(MessageBox.question(None,'Synthetische Rückfrage','Synthetische Aktion ausführen?',StandardButton.Yes|StandardButton.No,StandardButton.No),StandardButton.Yes)
  self.assertEqual(observed,[True,True])
 def test_rejection_keeps_safe_answer_and_message_plain(self):
  dialog=MessageDialog(None,'Synthetischer Hinweis','<b>Unveränderter Text</b>',StandardButton.Yes|StandardButton.No,StandardButton.No);self.addCleanup(dialog.close)
  dialog.reject();self.assertEqual(dialog.chosen,StandardButton.No);self.assertEqual(dialog.message.text(),'<b>Unveränderter Text</b>')
