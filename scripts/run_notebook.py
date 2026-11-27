import json,io,contextlib,os,traceback,sys
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
path=Path(sys.argv[1]).resolve(); root=path.parent.parent
os.chdir(root)
nb=json.loads(path.read_text()); scope={'__name__':'__main__'};count=0
for i,cell in enumerate(nb['cells']):
 if cell['cell_type']!='code':continue
 count+=1; outs=[]; buf=io.StringIO()
 def display(*values):
  for v in values:
   data={'text/plain':repr(v)}
   if hasattr(v,'_repr_html_'):
    h=v._repr_html_()
    if h:data['text/html']=h
   outs.append({'output_type':'display_data','data':data,'metadata':{}})
 scope['display']=display
 # The notebook's imported IPython display is replaced below before execution.
 source=''.join(cell['source']).replace('from IPython.display import display','# display is supplied by this execution wrapper')
 try:
  with contextlib.redirect_stdout(buf),contextlib.redirect_stderr(buf):exec(compile(source,f'{path.name}:cell{i}','exec'),scope)
 except Exception:
  print('FAILED CELL',i,traceback.format_exc());raise
 if buf.getvalue():outs.insert(0,{'output_type':'stream','name':'stdout','text':buf.getvalue()})
 cell['outputs']=outs;cell['execution_count']=count
 print('Completed cell',i,flush=True)
nb['metadata']['kernelspec']={'display_name':'Python 3','language':'python','name':'python3'}
path.write_text(json.dumps(nb,ensure_ascii=False,indent=1))
print('Saved executed notebook',path)
