"""Run with LibreOffice's Python runtime; use a private local UNO pipe only."""
import sys,time
from pathlib import Path
import uno
from com.sun.star.beans import PropertyValue
# UNO IDL constants, available even in runtimes without the optional offapi registry.
NEVER_EXECUTE = 0
NO_UPDATE = 0

def prop(name,value):
    result=PropertyValue();result.Name=name;result.Value=value;return result

def main():
    pipe=sys.argv[1]
    local=uno.getComponentContext()
    resolver=local.ServiceManager.createInstanceWithContext('com.sun.star.bridge.UnoUrlResolver',local)
    deadline=time.monotonic()+15
    while True:
        try:context=resolver.resolve('uno:pipe,name='+pipe+';urp;StarOffice.ComponentContext');break
        except Exception:
            if time.monotonic()>=deadline:raise
            time.sleep(.05)
    desktop=context.ServiceManager.createInstanceWithContext('com.sun.star.frame.Desktop',context)
    if sys.argv[2]=='--shutdown':desktop.terminate();return
    source,target,extension=sys.argv[2:]
    document=desktop.loadComponentFromURL(Path(source).resolve().as_uri(),'_blank',0,
        (prop('Hidden',True),prop('ReadOnly',True),prop('MacroExecutionMode',NEVER_EXECUTE),prop('UpdateDocMode',NO_UPDATE)))
    if document is None:raise RuntimeError('Office document could not be loaded')
    try:
        filter_name='calc_pdf_Export' if extension in ('.xls','.xlsx','.ods') else 'impress_pdf_Export' if extension in ('.ppt','.pptx','.odp') else 'writer_pdf_Export'
        document.storeToURL(Path(target).resolve().as_uri(),(prop('FilterName',filter_name),prop('Overwrite',True),prop('FilterData',(prop('SinglePageSheets',True),))))
    finally:document.close(True)
if __name__=='__main__':main()
