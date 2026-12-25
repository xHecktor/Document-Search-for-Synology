"""Real OCRmyPDF hook types with synthetic images and a fake local Paddle backend."""
import os
from pathlib import Path
import subprocess
import textwrap
import unittest


class PluginTests(unittest.TestCase):
    def test_actual_language_and_quarter_turns_use_local_requested_models(self):
        root=os.environ.get('SDS_PADDLE_TEST_ROOT')
        if not root:self.skipTest('optional isolated OCRmyPDF test runtime is missing')
        python=Path(root)/('runtime/Scripts/python.exe' if os.name=='nt' else 'runtime/bin/python')
        source=Path(__file__).resolve().parents[1]/'document_search/ocr/paddle_plugin.py'
        code=r'''
import importlib.util,sys,os,tempfile,json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
spec=importlib.util.spec_from_file_location('sds_plugin',sys.argv[1]);plugin=importlib.util.module_from_spec(spec);spec.loader.exec_module(plugin)
with tempfile.TemporaryDirectory() as folder:
 os.chdir(folder);root=Path(folder);(root/'PP-LCNet_x1_0_doc_ori').mkdir()
 os.environ.update(SDS_PADDLE_MODELS=str(root),SDS_PADDLE_RECOGNIZER='eslav_PP-OCRv5_mobile_rec',SDS_PADDLE_LANGUAGES='rus+eng',SDS_PADDLE_READY='rus+eng')
 path=root/'synthetic.png';Image.new('RGB',(100,100),'white').save(path)
 calls=[]
 class Fake:
  def __init__(self,**options):calls.append(options)
  def predict(self,path):return [{'rec_texts':['Привет 4826'],'rec_scores':[.99],'rec_polys':[[[1,1],[90,1],[90,20],[1,20]]]}]
 class Orientation:
  def __init__(self,**options):calls.append(options)
  def predict(self,path):return [{'label_names':[os.environ['TEST_ANGLE']],'scores':[.99]}]
 with patch.dict(sys.modules,{'paddleocr':SimpleNamespace(PaddleOCR=Fake,DocImgOrientationClassification=Orientation)}):
  tree,text=plugin.PaddleEngine.generate_ocr(path,None)
  assert tree.children[0].language=='rus' and tree.children[0].children[0].language=='rus'
  assert 'Привет' in text and plugin.PaddleEngine.languages(None)=={'rus','eng'}
  assert calls[0]['text_recognition_model_name']=='eslav_PP-OCRv5_mobile_rec'
  for angle,correction in [(90,270),(180,180)]:
   os.environ['TEST_ANGLE']=str(angle);result=plugin.PaddleEngine.get_orientation(path,None)
   assert result.angle==correction and result.confidence>15
  assert calls[-1]['model_dir']==str(root/'PP-LCNet_x1_0_doc_ori')
'''
        result=subprocess.run([str(python),'-c',textwrap.dedent(code),str(source)],capture_output=True,text=True,timeout=60)
        self.assertEqual(result.returncode,0,result.stderr[-2000:])

    def test_real_official_orientation_model_on_rotated_synthetic_document(self):
        root=os.environ.get('SDS_PADDLE_TEST_ROOT');models=os.environ.get('SDS_PADDLE_ORIENTATION_MODELS')
        if not root or not models:self.skipTest('optional official orientation model is missing')
        from PySide6.QtWidgets import QApplication
        _app =QApplication.instance() or QApplication([])
        from document_search.ocr.paddle_checks import check_orientation
        from document_search.tool_processes import run
        import threading
        check_orientation(Path(root),threading.Event(),run,models_root=Path(models))
