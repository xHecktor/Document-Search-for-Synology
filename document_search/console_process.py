"""One launch boundary: console children never create a Windows console window."""
import os
import subprocess
from . import diagnostics

CREATE_NO_WINDOW=0x08000000

def _options(command,purpose,gui,options):
    options=dict(options)
    hidden=os.name=='nt' and not gui
    if hidden:options['creationflags']=options.get('creationflags',0)|getattr(subprocess,'CREATE_NO_WINDOW',CREATE_NO_WINDOW)
    executable=(command.split()[0].strip('"') if isinstance(command,str) else str(command[0]))
    name=executable.replace('\\','/').rsplit('/',1)[-1]
    diagnostics.event('process_start',program=name[:128],purpose=purpose,hidden=hidden)
    return options

def popen(command,*args,purpose,gui=False,**options):
    return subprocess.Popen(command,*args,**_options(command,purpose,gui,options))

def run(command,*args,purpose,gui=False,**options):
    return subprocess.run(command,*args,**_options(command,purpose,gui,options))

def call(command,*args,purpose,gui=False,**options):
    return subprocess.call(command,*args,**_options(command,purpose,gui,options))

def check_output(command,*args,purpose,gui=False,**options):
    return subprocess.check_output(command,*args,**_options(command,purpose,gui,options))
