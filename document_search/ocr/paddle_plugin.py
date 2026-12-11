"""Local-only OCRmyPDF 17.13 bridge, loaded inside the isolated CPU runtime."""
import math
import os
from pathlib import Path
import json
import socket
import importlib.metadata

from ocrmypdf import hookimpl
from ocrmypdf.pluginspec import OcrEngine,OrientationConfidence
from ocrmypdf.hocrtransform import OcrElement,OcrClass,BoundingBox,Baseline

_PIPELINE=None
_ORIENTATION=None


def no_network(*args,**kwargs):
    raise OSError('Netzwerkzugriff ist während lokaler OCR gesperrt.')


def offline():
    os.environ['PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK']='True'
    os.environ['HF_HUB_OFFLINE']='1'
    os.environ['TRANSFORMERS_OFFLINE']='1'
    os.environ['CUDA_VISIBLE_DEVICES']=''
    os.environ['OMP_NUM_THREADS']='2'
    # All inference caches live inside the private per-document work directory.
    cache=Path.cwd()/'paddle-cache'
    os.environ['PADDLE_PDX_CACHE_HOME']=str(cache/'paddlex')
    os.environ['PADDLE_HOME']=str(cache/'paddle')
    os.environ['PADDLE_EXTENSION_DIR']=str(cache/'extensions')
    os.environ['XDG_CACHE_HOME']=str(cache)
    socket.create_connection=no_network
    socket.socket.connect=no_network
    socket.socket.connect_ex=no_network
    socket.socket.sendto=no_network


@hookimpl
def initialize(plugin_manager):
    # Supported pluggy initialization: no Tesseract preflight or engine fallback.
    plugin_manager.set_blocked('ocrmypdf.builtin_plugins.tesseract_ocr')
    offline()


@hookimpl
def register_options():
    # OCRmyPDF 17.13's generic validator still reads the default Tesseract
    # option namespace even for alternative engines. Register only its model,
    # without its executable checks or implementation.
    from ocrmypdf.builtin_plugins.tesseract_ocr import TesseractOptions
    return {'tesseract':TesseractOptions}


def progress(page,done):
    target=os.environ.get('SDS_OCR_PROGRESS')
    if not target:return
    path=Path(target);temporary=path.with_suffix('.part')
    temporary.write_text(json.dumps({'page':page+1,'done':bool(done)}),encoding='utf-8')
    temporary.replace(path)


class PaddleEngine(OcrEngine):
    @staticmethod
    def version():return importlib.metadata.version('paddleocr')
    @staticmethod
    def creator_tag(options):return 'PaddleOCR '+PaddleEngine.version()+' lokal'
    def __str__(self):return PaddleEngine.creator_tag(None)
    @staticmethod
    def languages(options):return set(os.environ.get('SDS_PADDLE_READY','deu+eng').split('+'))
    @staticmethod
    def get_orientation(input_file,options):
        global _ORIENTATION
        offline()
        root=Path(os.environ['SDS_PADDLE_MODELS'])/'PP-LCNet_x1_0_doc_ori'
        if not root.is_dir():return OrientationConfidence(0,0)
        if _ORIENTATION is None:
            from paddleocr import DocImgOrientationClassification
            _ORIENTATION=DocImgOrientationClassification(model_name='PP-LCNet_x1_0_doc_ori',model_dir=str(root),device='cpu',enable_mkldnn=False)
        for result in _ORIENTATION.predict(str(input_file)):
            data=result.json['res'] if hasattr(result,'json') else result
            angle=int(data['label_names'][0]);score=float(data['scores'][0])
            if angle not in (0,90,180,270) or not math.isfinite(score):raise ValueError('Ungültige Ausrichtung.')
            # OCRmyPDF consumes the clockwise correction, classifier labels describe
            # the counterclockwise rotation required by Paddle's preprocessor.
            return OrientationConfidence((-angle)%360,100*max(0,min(score,1)) if score>=.9 else 0)
        return OrientationConfidence(0,0)
    @staticmethod
    def generate_hocr(*args,**kwargs):raise RuntimeError('Der moderne OCR-Element-Pfad ist erforderlich.')
    @staticmethod
    def generate_pdf(*args,**kwargs):raise RuntimeError('Der moderne OCR-Element-Pfad ist erforderlich.')
    @staticmethod
    def supports_generate_ocr():return True
    @staticmethod
    def generate_ocr(input_file,options,page_number=0):
        global _PIPELINE
        offline();progress(page_number,False)
        from PIL import Image
        with Image.open(input_file) as image:
            width,height=image.size;dpi=image.info.get('dpi',(300,300))[0]
        if width*height>40_000_000:raise ValueError('Prüfgrenze für Rasterbild überschritten.')
        root=Path(os.environ['SDS_PADDLE_MODELS'])
        if _PIPELINE is None:
            from paddleocr import PaddleOCR
            _PIPELINE=PaddleOCR(device='cpu',cpu_threads=2,enable_mkldnn=False,
                text_detection_model_name='PP-OCRv5_mobile_det',text_detection_model_dir=str(root/'PP-OCRv5_mobile_det'),
                text_recognition_model_name=os.environ.get('SDS_PADDLE_RECOGNIZER','latin_PP-OCRv5_mobile_rec'),text_recognition_model_dir=str(root/os.environ.get('SDS_PADDLE_RECOGNIZER','latin_PP-OCRv5_mobile_rec')),
                use_doc_orientation_classify=False,use_doc_unwarping=False,use_textline_orientation=False,
                text_recognition_batch_size=1,text_det_limit_side_len=2048,text_det_limit_type='max')
        language=os.environ.get('SDS_PADDLE_LANGUAGES','deu').split('+')[0]
        tree=OcrElement(OcrClass.PAGE,bbox=BoundingBox(0,0,width,height),dpi=float(dpi),page_number=page_number)
        paragraph=OcrElement(OcrClass.PARAGRAPH,bbox=tree.bbox,language=language);tree.children.append(paragraph)
        text=[];count=0
        for result in _PIPELINE.predict(str(input_file)):
            data=result.json['res'] if hasattr(result,'json') else result
            words=data['rec_texts'];scores=data['rec_scores'];polygons=data['rec_polys']
            if not len(words)==len(scores)==len(polygons):raise ValueError('Unvollständige OCR-Ergebnisse.')
            for word,score,polygon in zip(words,scores,polygons):
                count+=1
                if count>10000 or not isinstance(word,str) or len(word)>4096:raise ValueError('OCR-Ergebnis überschreitet die Grenze.')
                if not word.strip():continue
                points=[(float(x),float(y)) for x,y in polygon]
                if len(points)!=4 or any(not math.isfinite(n) for p in points for n in p):raise ValueError('Ungültige OCR-Geometrie.')
                left=max(0,min(x for x,y in points));right=min(width,max(x for x,y in points))
                top=max(0,min(y for x,y in points));bottom=min(height,max(y for x,y in points))
                if right<=left or bottom<=top:continue
                bbox=BoundingBox(left,top,right,bottom)
                line=OcrElement(OcrClass.LINE,bbox=bbox,baseline=Baseline(0,-.15*(bottom-top)),language=language)
                line.children.append(OcrElement(OcrClass.WORD,bbox=bbox,text=word,confidence=max(0,min(1,float(score))),language=language))
                paragraph.children.append(line);text.append(word)
        progress(page_number,True)
        return tree,'\n'.join(text)


@hookimpl
def get_ocr_engine(options):return PaddleEngine()
