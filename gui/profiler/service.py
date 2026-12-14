"""Local browser profiler jobs. The bridge retains exclusive serial ownership."""
import asyncio
import json
import math
import re
import sys
import threading
from time import monotonic
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from aiohttp import web

from .profile_core import Board, FastSerial, PRE_SECONDS, save_take, settings


def routes(app, bridge, cfg):
    jobs = {}
    tasks = set()
    browsed = {}
    picker_lock = asyncio.Lock()
    root = lambda: Path(cfg.get('profiler_output', Path(__file__).parent/'Output'))
    legacy = lambda: Path(cfg.get('profiler_legacy_output', Path(__file__).resolve().parents[2]/'pedal_profiler'/'Output'))

    def saved_paths():
        yield from ((key,path) for key,(path,_) in browsed.items())
        for base, prefix, pattern in ((root(), '', '*/session.json'), (legacy(), 'legacy~', '**/session.json')):
            for manifest in base.glob(pattern):
                path=manifest.parent
                if not path.resolve().is_relative_to(base.resolve()): continue
                parts=path.relative_to(base).parts
                if parts and all(re.fullmatch(r'[A-Za-z0-9_ .-]{1,120}', p) for p in parts):
                    yield prefix+'~'.join(parts), path

    def lookup(req):
        try:
            return jobs[req.match_info['id']]
        except KeyError:
            raise web.HTTPNotFound(text='Unknown session. Use Resume to reopen a saved session.')

    def snapshot(job):
        m = job['manifest']; i = job['index']; points = m['points']
        return dict(id=job['id'], name=job['path'].name, mode=m['mode'], point=points[i] if i<len(points) else None,
                    knobs=m['knobs'], settings=len(points), setting=min(i+1,len(points)), takes=len(m['takes']),
                    busy=job['busy'], status=job['status'], message=job['message'], simulated=m['simulated'],
                    files=[t['file'] for t in m['takes']], calibration=job.get('selected_calibration') or m.get('calibration'),
                    legacy=external(job), build=job.get('build'),
                    matrix=matrix_progress(job),
                    progress=capture_progress(job),
                    training_progress=job.get('training_progress') if job['busy'] and job['status']=='build' else None,
                    comparison=bool(job.get('build') and (job['path']/job['build']/'setting-0001'/'validation.wav').is_file()))

    def matrix_progress(job):
        tones=job['tones']
        if not tones: return None
        setting=min(job['index']+1,len(job['manifest']['points']))
        saved=job['matrix_saved'].get(setting,{})
        running=job.get('matrix_running') if job['busy'] and job['status']=='record' else None
        return dict(setting=setting, points=tones, states=[saved.get(i,'active' if running==i else 'pending') for i,_,_ in tones])

    def external(job):
        return job['id'].startswith(('legacy~','browse~'))

    def audio_seconds(m, kind, extra):
        if kind=='stepped':
            f=extra['frequency_hz']
            return PRE_SECONDS+max(.04,3/f)+max(extra['seconds'],5/f)+.2
        if kind=='decay': return PRE_SECONDS+extra['seconds']+.25
        return PRE_SECONDS+m['sweep_seconds']+m['tail_seconds']

    def capture_progress(job):
        m=job['manifest']; sequence=job['sequence']; count=len(sequence)
        total=count*len(m['points']); saved=job['saved_takes']
        setting=job['index']+1
        remaining=[i for i in range(1,count+1) if (setting,i) not in saved] if setting<=len(m['points']) else []
        running=job.get('capture_running') if job['busy'] and job['status']=='record' else None
        seconds=None
        if running:
            observed=job['capture_timings']
            audio_total=sum(audio for _,audio in observed)
            # Scale by the observed end-to-end transfer/processing time, not just the tone duration.
            scale=sum(elapsed for elapsed,_ in observed)/audio_total if audio_total else None
            if scale is not None:
                seconds=sum(audio_seconds(m,sequence[i-1][0],sequence[i-1][2])*scale for i in remaining if i!=running[0])
                if running[0] in remaining:
                    seconds+=max(0.,running[2]*scale-(monotonic()-running[1]))
        return dict(total=total,remaining=max(0,total-len(saved)),setting_remaining=len(remaining),
                    setting_total=count,active_take=running[0] if running else None,remaining_seconds=seconds,
                    finished_at=job.get('capture_finished_at'))

    async def page(_):
        return web.FileResponse(Path(__file__).with_name('profiler.html'), headers={'Cache-Control':'no-store'})

    async def sessions(_):
        rows=[]
        for key,path in saved_paths():
            try: m=json.loads((path/('session.json' if (path/'session.json').is_file() else 'loopback.json')).read_text(encoding='utf-8'))
            except (OSError,ValueError): continue
            if not isinstance(m,dict): continue
            loop=m.get('mode')=='loopback' or (path/'loopback.json').is_file()
            if loop or m.get('takes') or not key.startswith('legacy~'):
                rows.append(dict(id=key, name=path.name, pedal=m.get('pedal','Pedal'), simulated=m.get('simulated',False),
                                 takes=len(m.get('takes',[])), loopback=loop))
        return web.json_response(sorted(rows,key=lambda r:r['name'],reverse=True))

    async def browse(req):
        # A native picker grants access only to a folder explicitly chosen on this PC.
        origin=urlsplit(req.headers.get('Origin',''))
        if (req.remote not in ('127.0.0.1','::1') or origin.scheme not in ('http','https')
                or origin.hostname not in ('localhost','127.0.0.1','::1') or origin.netloc!=req.host):
            raise web.HTTPForbidden(text='Browse is available from the local profiler page only.')
        kind=req.match_info['kind']
        if kind not in ('session','loopback'): raise web.HTTPNotFound()
        if picker_lock.locked(): raise web.HTTPConflict(text='A folder picker is already open.')
        async with picker_lock:
            initial=root() if root().is_dir() else legacy()
            script=('import json,sys,tkinter as tk; from tkinter import filedialog; '
                    'root=tk.Tk(); root.withdraw(); root.attributes("-topmost",True); '
                    'print(json.dumps(filedialog.askdirectory(parent=root,title=sys.argv[1],'
                    'initialdir=sys.argv[2],mustexist=True))); root.destroy()')
            proc=await asyncio.create_subprocess_exec(sys.executable,'-c',script,
                'Choose recorded pedal session folder' if kind=='session' else 'Choose loopback session folder',
                str(initial),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
            try:
                stdout,_=await asyncio.wait_for(proc.communicate(),timeout=300)
            except (asyncio.TimeoutError,asyncio.CancelledError) as exc:
                if proc.returncode is None: proc.kill()
                await proc.communicate()
                if isinstance(exc,asyncio.TimeoutError): raise web.HTTPRequestTimeout(text='Folder selection timed out.') from exc
                raise
            if proc.returncode: raise web.HTTPServiceUnavailable(text='Could not open the Windows folder picker.')
            chosen=json.loads(stdout)
            if not chosen: return web.json_response({'id':None})
            path=Path(chosen).resolve()
            try:
                m=json.loads((path/('session.json' if kind=='session' else 'loopback.json')).read_text(encoding='utf-8'))
                if kind=='session' and (m.get('mode') not in ('fixed','one','all') or not m.get('takes')):
                    raise ValueError('Choose a pedal recording folder containing session.json and its WAVs.')
                if kind=='loopback' and (not m.get('valid') or m.get('sample_rate')!=96000):
                    raise ValueError('Choose a folder containing a valid 96 kHz loopback.json.')
            except (OSError,ValueError,AttributeError) as exc:
                if isinstance(exc, OSError):
                    raise web.HTTPBadRequest(text=f'The selected folder does not contain {"session.json" if kind=="session" else "loopback.json"}.') from exc
                raise web.HTTPBadRequest(text=str(exc)) from exc
            key=next((key for key,existing in saved_paths() if existing.resolve()==path),None)
            if key is None:
                key='browse~'+uuid4().hex; browsed[key]=(path,kind)
            return web.json_response({'id':key})

    def register(path, m, key=None):
        sequence=list(plan(m))
        tones=[(i,db,extra['frequency_hz']) for i,(kind,db,extra) in enumerate(sequence,1) if kind=='stepped']
        by_take={i for i,_,_ in tones}
        matrix_saved={}
        for take in m['takes'] if tones else ():
            match=re.fullmatch(r'(\d+)-(\d+)\.wav',take['file'])
            if not match or take.get('excitation')!='stepped': continue
            setting,i=map(int,match.groups())
            if i in by_take and (path/take['file']).is_file():
                matrix_saved.setdefault(setting,{})[i]=tone_result(take)
        job = dict(id=key or path.name,path=path, manifest=m, index=0, busy=False, message='', status='ready',
                   sequence=sequence,tones=tones,matrix_saved=matrix_saved,saved_takes=set(),capture_timings=[])
        for take in m['takes']:
            match=re.fullmatch(r'(\d+)-(\d+)\.wav',take['file'])
            if match and (path/take['file']).is_file():
                setting,i=map(int,match.groups())
                if 1<=setting<=len(m['points']) and 1<=i<=len(sequence): job['saved_takes'].add((setting,i))
        previously_built=sorted(p.parent.name for p in path.glob('capture-build-*/sabv3_APP.bin') if (p.parent/'build.json').is_file())
        if previously_built: job['build']=previously_built[-1]
        advance(job); jobs[job['id']]=job; return job

    def plan(m):
        if m['mode']=='loopback':
            yield from [('log',level,{}) for level in m['levels_dbfs']]
            if m.get('repeat_loopback'):
                yield from [('log',level,{}) for level in m['levels_dbfs']]
        else:
            yield from [(kind,level,{}) for kind in m['signals'] for level in m['levels_dbfs']]
            if m.get('detail'):
                from .diagnostics import diagnostic_jobs
                yield from diagnostic_jobs(m['detail'], m['frequency_hz'], m['levels_dbfs'])

    def advance(job):
        m=job['manifest']; count=len(job['sequence']); i=job['index']
        while i<len(m['points']) and all((i+1,j) in job['saved_takes'] for j in range(1,count+1)):
            i+=1
        job.update(index=i,status='complete' if i==len(m['points']) else 'ready')

    def folder(name):
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,120}',name):
            raise ValueError('Invalid session name.')
        path=root()/name
        if path.resolve().parent!=root().resolve(): raise ValueError('Session must be inside profiler Output.')
        return path

    def read_loopback(name):
        path=dict(saved_paths()).get(name)
        if path is None: raise ValueError('Saved loopback not found.')
        return json.loads((path/'loopback.json').read_text(encoding='utf-8'))

    async def loopback_response(req):
        try:
            cal=await asyncio.to_thread(read_loopback,req.match_info['id'])
        except (OSError,ValueError) as exc:
            raise web.HTTPNotFound(text='No saved loopback response was found.') from exc
        return web.json_response(cal,headers={'Cache-Control':'no-store'})

    def calibration(name, mock, levels=None):
        cal=read_loopback(name)
        if (not cal['valid'] or cal['simulated']!=mock or cal['sample_rate']!=96000
                or type(cal.get('lag_samples')) is not int or not 0<=cal['lag_samples']<=3840
                or (levels is not None and max(levels)>cal['tested_limit_dbfs'])):
            raise ValueError('Calibration mode, sample rate or tested safe level does not match.')
        return cal

    async def create(req):
        from .measurement import automatic_signals, write_json
        try:
            data=await req.json(); mode=data.get('mode','fixed'); mock=data.get('simulated',True)
            if type(mock) is not bool or not mock and cfg['mock']: raise ValueError('Bridge is in demo mode.')
            if 'resume' in data:
                key=data['resume']; dest=dict(saved_paths()).get(key)
                if dest is None: raise ValueError('Recorded session not found.')
                if browsed.get(key,(None,None))[1]=='loopback': raise ValueError('Select the loopback in Saved loopback.')
                existing=jobs.get(key)
                m=existing['manifest'] if existing else json.loads((dest/'session.json').read_text(encoding='utf-8'))
                selected=None
                if data.get('calibration') and m['mode']!='loopback' and not (existing and existing['busy']):
                    selected=calibration(data['calibration'],m['simulated'])
                job=existing or register(dest,m,key)
                if selected is not None: job['selected_calibration']=selected
                return web.json_response(snapshot(job))
            knobs=data.get('knobs',[]); fixed=data.get('fixed',[]); grid=data.get('grid',[0,50,100]); swept=data.get('swept',0)
            if not isinstance(knobs,list) or len(knobs)>12 or any(not isinstance(n,str) or not 1<=len(n.strip())<=40 for n in knobs): raise ValueError('Enter up to 12 nonempty knob names.')
            if len(fixed)!=len(knobs) or any(type(v) is not int or not 0<=v<=100 for v in fixed): raise ValueError('Enter one position (0–100%) per knob.')
            if mode not in ('loopback','fixed','one','all'): raise ValueError('Unknown profiling mode.')
            if mode in ('one','all') and (not knobs or not grid or any(type(v) is not int or not 0<=v<=100 for v in grid) or grid!=sorted(set(grid)) or type(swept) is not int or (mode=='all' and len(grid)**len(knobs)>1024)):
                raise ValueError('Use sorted unique grid values 0–100 and at most 1,024 settings.')
            points=[[]] if mode=='loopback' else list(settings(mode,fixed,swept,grid))
            levels=[-36.,-24.,-12.] if mode=='loopback' else list(map(float,data.get('levels',[-36,-24,-12])))
            if not levels or len(levels)>32 or len(levels)!=len(set(levels)) or any(not -80<=v<=-6.1 for v in levels): raise ValueError('Use unique drive levels between −80 and −6.1 dBFS.')
            low,high=map(float,data.get('band',[20,20000])); duration=float(data.get('duration',.6)); tail=float(data.get('tail',.3))
            if not (20<=low<high<=20000 and .2<=duration<=1.8 and .1<=tail and duration+tail+PRE_SECONDS<=2.00000001): raise ValueError('Invalid band or duration; a buffered take must fit within 2 seconds.')
            cal=None
            if mode!='loopback' and data.get('calibration'):
                cal=calibration(data['calibration'],mock,levels)
            m=dict(pedal=str(data.get('pedal','Pedal'))[:80],mode=mode,knobs=[] if mode=='loopback' else knobs,
                   points=points,levels_dbfs=levels,frequency_hz=[low,high],pre_seconds=PRE_SECONDS,
                   sweep_seconds=duration,tail_seconds=tail,signals=['log'] if mode=='loopback' else automatic_signals(),
                   calibration=cal,simulated=mock,takes=[],sample_rate=96000,block_frames=64,channels=['OUT1 stimulus','IN2 capture'])
            if mode=='loopback':
                m['repeat_loopback']=True
                if data.get('bode') is not None:
                    from .measurement import bode_grid
                    bode=data['bode']; bode_grid(bode['mode'],bode['step'],[low,high])
                    m['bode']=dict(mode=bode['mode'],step=bode['step'])
            if mode!='loopback' and data.get('detail'):
                from .diagnostics import detail_config
                m['detail']=detail_config(data['detail'])
                extra=sum(1 for _ in plan(m))
                if extra*len(points)>12000: raise ValueError('Use fewer positions or a smaller measurement matrix (12,000 take limit).')
            dest=folder(('loopback-' if mode=='loopback' else 'pedal-profile-')+datetime.now().strftime('%Y%m%d-%H%M%S-')+uuid4().hex[:8]); dest.mkdir(parents=True)
            write_json(dest/'session.json',m)
            return web.json_response(snapshot(register(dest,m)))
        except (ValueError,TypeError,KeyError,OSError,AttributeError) as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc

    def tone_result(take):
        return 'warning' if take.get('near_clipping') or take.get('near_silence') else 'saved'

    def record_sync(job):
        from .measurement import analyze_session, stimulus, write_json
        m=job['manifest']; point=m['points'][job['index']]; setting=job['index']+1; original=None
        if m['simulated']:
            class Demo:
                rate,block=96000,64
                def capture(self,pcm,stop):
                    if stop.is_set(): raise InterruptedError('Cancelled.')
                    import numpy as np
                    from .measurement import unpack
                    x=unpack(pcm); y=x if m['mode']=='loopback' else .2*np.tanh(5*x)
                    q=np.round(np.r_[np.zeros(208),y[:-208]]*8388608).astype(np.int32)
                    return np.column_stack((q,q>>8,q>>16)).astype(np.uint8).tobytes()
            board=Demo()
        else:
            if cfg['mock']: raise RuntimeError('Bridge is in demo mode.')
            if bridge.dev is None: bridge._connect_and_read()
            original=bridge.dev.t
            board=Board(bridge.dev)
            if hasattr(original,'in_waiting'): bridge.dev.t=FastSerial(original)
        try:
            if (board.rate,board.block)!=(96000,64): raise RuntimeError('Requires 96 kHz / 64-frame profiler firmware.')
            for i,(kind,db,extra) in enumerate(job['sequence'],1):
                if job['stop'].is_set(): raise InterruptedError('Cancelled.')
                name=f'{setting:04}-{i:02}.wav'; path=job['path']/name
                if any(t['file']==name for t in m['takes']) and path.is_file(): continue
                started=monotonic(); duration=audio_seconds(m,kind,extra)
                job['capture_running']=(i,started,duration)
                job['matrix_running']=i if kind=='stepped' else None
                job['message']=f'Setting {setting} · take {i}: {kind}, {db:g} dBFS'
                meta={}
                if extra:
                    from .diagnostics import diagnostic_stimulus, diagnostic_score
                    x,meta=diagnostic_stimulus(kind,board.rate,board.block,db,extra)
                else:
                    x=stimulus(kind,board.rate,board.block,db,m['sweep_seconds'],m['tail_seconds'],*m['frequency_hz'])
                y=board.capture(x,job['stop']); peak=save_take(path,board.rate,x,y)
                take=dict(file=name,setting=setting,positions_percent=point,drive_dbfs=db,excitation=kind,
                          timestamp_utc=datetime.now(timezone.utc).isoformat(),adc_peak_dbfs=20*math.log10(peak) if peak else None,
                          near_clipping=peak>=.995,near_silence=peak<1e-4,**meta)
                if extra: take['diagnostics']=diagnostic_score(x,y,board.rate,meta,m.get('calibration'))
                m['takes']=[t for t in m['takes'] if t['file']!=name]+[take]; write_json(job['path']/'session.json',m)
                job['saved_takes'].add((setting,i))
                job['capture_timings']=(job['capture_timings']+[(monotonic()-started,duration)])[-20:]
                if kind=='stepped': job['matrix_saved'].setdefault(setting,{})[i]=tone_result(take)
            if m['mode']=='loopback':
                cal=analyze_session(job['path'],calibration=True)
                if m.get('repeat_loopback') and cal['valid']:
                    from scipy.io import wavfile
                    from .precision_capture import repeat_error
                    repeat={}
                    for j,level in enumerate(m['levels_dbfs'],1):
                        name=lambda i: job['path']/f'0001-{i:02}.wav'
                        _,a=wavfile.read(name(j)); _,b=wavfile.read(name(j+len(m['levels_dbfs'])))
                        repeat[str(level)]=repeat_error(a[:,1].astype(float)/2147483648.,b[:,1].astype(float)/2147483648.,board.rate,m['sweep_seconds'],cal['lag_samples'])
                    cal.update(repeatability_measured=True,repeat_nrmse_by_level=repeat)
                write_json(job['path']/'loopback.json',cal)
                m['calibration']=cal; write_json(job['path']/'session.json',m)
        finally:
            if original is not None: bridge.dev.t=original

    async def worker(job, action):
        try:
            if action=='record':
                if job['manifest']['simulated']: await asyncio.to_thread(record_sync,job)
                else: await bridge._run(record_sync,job)
                advance(job)
                if job['status']=='complete': job['capture_finished_at']=datetime.now(timezone.utc).isoformat()
                job['message']='Recording saved.'
                if job['manifest']['mode']=='loopback' and not job['manifest']['calibration']['valid']:
                    job['message']='Loopback was not accepted; recordings were saved.'
            else:
                from .build_capture import build_capture
                p,err,_,_=await asyncio.to_thread(
                    build_capture,job['path'],None,lambda s: job.update(message=s),job['stop'],
                    saved_loopback=job.get('selected_calibration'),balanced=job['balanced'],staged=job['staged'],
                    feedback3=job['feedback3'],auto_drive=job.get('auto_drive',False),epochs=job['epochs'],fit_budget=job['fit_budget'],
                    on_progress=lambda **state: job.update(training_progress=state))
                job.update(build=p.parent.name,status='complete',message=f'Built (not flashed); validation NRMSE: {err:.3%}')
        except InterruptedError:
            job.update(status='ready' if action=='record' else 'complete',message='Cancelled. Existing takes retained.')
        except Exception as exc:
            job.update(status='error',message=str(exc))
        finally:
            job['matrix_running']=None
            job['capture_running']=None
            if action=='record' and not job['manifest']['simulated']:
                bridge.profiler_active=False
            job['busy']=False

    async def operation(req):
        job=lookup(req); action=req.match_info['action']
        if action=='cancel':
            if job['busy']: job['stop'].set()
        elif action in ('record','build'):
            if job['busy']: raise web.HTTPConflict(text='Session already running.')
            data=await req.json()
            if action=='build':
                auto_drive=data.get('auto_drive') is True
                if auto_drive and job['manifest']['mode']!='fixed':
                    raise web.HTTPBadRequest(text='Auto drive requires a fixed sound.')
                feedback3=auto_drive or data.get('feedback3') is True
                if feedback3 and (job['manifest']['mode'] not in ('fixed','one','all') or data.get('staged') or data.get('balanced') or data.get('epochs') is not None or 'fit_budget' in data):
                    raise web.HTTPBadRequest(text='Select optimized feedback without other fitting options.')
                staged=data.get('staged') is True and job['manifest']['mode']=='fixed'
                epochs=data.get('epochs'); fit_budget=data.get('fit_budget',65)
                if epochs is not None and (staged or type(epochs) is not int or not 1<=epochs<=100):
                    raise web.HTTPBadRequest(text='Use 1–100 whole epochs for Original training or Experimental balanced loss.')
                if type(fit_budget) is not int or not 1<=fit_budget<=1000 or ('fit_budget' in data and not staged):
                    raise web.HTTPBadRequest(text='Use 1–1,000 whole evaluations for Staged fit.')
            if action=='record' and (external(job) or job['index']>=len(job['manifest']['points']) or data.get('confirmed') is not True):
                raise web.HTTPBadRequest(text='Confirm wiring and knob settings, and select an unfinished session.')
            if action=='build' and 'calibration' in data:
                try:
                    job['selected_calibration']=calibration(data['calibration'],job['manifest']['simulated']) if data['calibration'] else None
                except (ValueError,TypeError,KeyError,OSError) as exc:
                    raise web.HTTPBadRequest(text=str(exc)) from exc
            if action=='build' and (job['index']<len(job['manifest']['points']) or job['manifest']['mode']=='loopback' or not (job.get('selected_calibration') or job['manifest'].get('calibration') or {}).get('valid')):
                raise web.HTTPBadRequest(text='Finish the pedal session with a valid loopback before building.')
            if action=='record' and not job['manifest']['simulated']:
                if bridge.profiler_active: raise web.HTTPConflict(text='Another profiler session owns the DSP.')
                bridge.profiler_active=True
            job.update(busy=True,status=action,message='Starting…',stop=threading.Event())
            if action=='build':
                job['balanced']=data.get('balanced') is True
                job.update(auto_drive=auto_drive, feedback3=feedback3, staged=staged, epochs=epochs, fit_budget=fit_budget, training_progress=dict(phase='preparing'))
            task=asyncio.create_task(worker(job,action)); tasks.add(task); task.add_done_callback(tasks.discard)
        else: raise web.HTTPNotFound()
        return web.json_response(snapshot(job))

    async def status(req):
        return web.json_response(snapshot(lookup(req)))

    async def take(req):
        job=lookup(req); name=req.match_info['name']
        if not re.fullmatch(r'[A-Za-z0-9_.-]+',name) or name in ('.','..'): raise web.HTTPNotFound()
        if name=='session.json': return web.FileResponse(job['path']/name)
        if name=='sabv3_APP.bin' and job.get('build'):
            return web.FileResponse(job['path']/job['build']/name,headers={'Content-Disposition': 'attachment; filename="sabv3_APP.bin"'})
        if name in ('tracking.json','result.txt') and job.get('build'):
            from .results import tracking, text_report
            folder=job['path']/job['build']
            if not (folder/'build.json').is_file(): raise web.HTTPNotFound()
            data=json.loads((folder/'build.json').read_text(encoding='utf-8'))
            view=tracking(job['manifest'],data,folder.name)
            headers={'Cache-Control':'no-store'}
            if name=='tracking.json':
                return web.json_response(dict(view,bank_bytes=data.get('bank_bytes'),
                    settings=[dict(setting=r.get('setting'),positions=r.get('positions') or [])
                              for r in data.get('reports',[]) if r.get('nrmse') is not None]),headers=headers)
            headers['Content-Disposition']='attachment; filename="result.txt"'
            return web.Response(text=text_report(view),content_type='text/plain',headers=headers)
        if name=='build.json' and job.get('build'):
            path=job['path']/job['build']/name
            if not path.is_file(): raise web.HTTPNotFound(text='This build has no validation report.')
            return web.FileResponse(path,headers={'Cache-Control':'no-store'})
        if name=='validation.wav' and job.get('build'):
            setting=req.query.get('setting','1')
            if not re.fullmatch(r'[1-9][0-9]{0,3}',setting) or int(setting)>len(job['manifest']['points']):
                raise web.HTTPBadRequest(text='Invalid validation setting.')
            path=job['path']/job['build']/f'setting-{int(setting):04d}'/name
            if not path.is_file(): raise web.HTTPNotFound(text='This build has no comparison WAV.')
            channel=req.query.get('channel')
            if channel in ('pedal','model'):
                from io import BytesIO
                from scipy.io import wavfile
                rate,pcm=await asyncio.to_thread(wavfile.read,path)
                wav=BytesIO(); wavfile.write(wav,rate,pcm[:,1 if channel=='pedal' else 2])
                return web.Response(body=wav.getvalue(),content_type='audio/wav')
            return web.FileResponse(path,headers={'Content-Disposition': 'attachment; filename="validation.wav"'})
        if not any(t['file']==name for t in job['manifest']['takes']): raise web.HTTPNotFound()
        if req.query.get('channel') in ('input','return'):
            from io import BytesIO
            from scipy.io import wavfile
            rate,pcm=await asyncio.to_thread(wavfile.read,job['path']/name)
            wav=BytesIO(); wavfile.write(wav,rate,pcm[:,0 if req.query['channel']=='input' else 1])
            return web.Response(body=wav.getvalue(),content_type='audio/wav')
        return web.FileResponse(job['path']/name)

    async def cleanup(_):
        for job in jobs.values():
            if job['busy']: job['stop'].set()
        if tasks: await asyncio.gather(*tasks,return_exceptions=True)

    app.router.add_get('/profiler',page)
    app.router.add_get('/api/profiler/sessions',sessions)
    app.router.add_get('/api/profiler/loopback/{id}',loopback_response)
    app.router.add_post('/api/profiler/session',create)
    app.router.add_post('/api/profiler/browse/{kind}',browse)
    app.router.add_get('/api/profiler/{id}',status)
    app.router.add_post('/api/profiler/{id}/{action}',operation)
    app.router.add_get('/api/profiler/{id}/take/{name}',take)
    app.on_cleanup.append(cleanup)
