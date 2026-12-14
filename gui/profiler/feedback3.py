"""Fixed overdrive: fit and validate the same float32 kernel that is exported to Capture."""
import ctypes
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from scipy import optimize, signal
from scipy.io import wavfile

from .fixed_model import RATE, load_take
from .measurement import write_json
from .results import write_build

DELAY = 20  # Two centered, padded 31-tap FIRs at 3x, causal in the MCU kernel.
METHOD = 'Optimized feedback 3×'
TEMPLATE = Path(__file__).with_name('capture_feedback3.c.in')
STATE = '''typedef struct {
    float z[8], hp[4], hist, up[42], down[132], low[7], delay[11][13];
    int i, j, k;
} Feedback3State;'''
# Fixed sparsity pattern of the measured M7 kernel, not fixed correction gains.
MASK = np.array([2,13,16,27,28,33,41,46,55,56,58,59,60,62,63,74,83,86,87,88,89,90,91,97])
# TS808-derived starting point in log units (except asymmetry, damping and shelf taps).
SEED = np.array([3.122802866,2.171859869,6.601862321,4.668507914,4.202309071,-2.760363924,
                 3.421920487,10.616126629,5.619821206,11.870599909,-1.304966919,-1.507535322,
                 11.870599909,6.726574930,5.617082835,.567073244,.018389863,-.451300748,
                 1.942664041,.076061352,1.075465241,1.132919174,-5.298317367,-.231667816])


def split(rows):
    train, tune, test, tones = [], [], [], []
    seen = set()
    for r in rows:
        if r.get('near_clipping') or r.get('near_silence') or not r.get('signal_integrity', {}).get('valid',True):
            continue
        name = Path(r['file']).name.casefold()
        if name in seen or r['setting'] != 1:
            raise ValueError('Feedback needs distinct WAVs at a single setting.')
        seen.add(name)
        kind = r['excitation']
        if kind in ('log','white','pink','decay'):
            train.append(r)
        elif kind == 'stepped':
            tones.append(r)
        elif kind == 'amplitude':
            tune.append(r)
        elif kind in ('multitone','band_noise','am_noise','bursts','guitar'):
            test.append(r)
    tones.sort(key=lambda t:(t['drive_dbfs'],t['frequency_hz']))
    train.extend(tones[i] for i in np.linspace(0,len(tones)-1,min(len(tones),13),dtype=int))
    if not train or not tune or not test:
        raise ValueError('Feedback requires usable training, amplitude and independent test signals. Try Original training.')
    return train,tune,test


def coefficients(p):
    fs = 3*RATE
    freq = np.exp(p)
    sos = np.zeros((7,6))
    for k,j in ((0,0),(2,2),(3,1)):
        sos[k] = signal.butter(1,freq[j],'high',fs=fs,output='sos')[0]
    for k,j,l in ((4,7,8),(6,14,13)):
        b,a = signal.bilinear([1/(2*np.pi*freq[j]),1],[1/(2*np.pi*freq[l]),1],fs=fs)
        sos[k] = np.r_[b,0,a,0]
    sos[1] = signal.butter(1,freq[12],fs=fs,output='sos')[0]
    sos[5] = signal.butter(2,freq[9],fs=fs,output='sos')[0]
    sos[1,:2] += [p[17],-p[17]]
    sos[5,:3] += [p[18],p[19]-p[18],-p[19]]
    gc = 2*RATE*freq[4]*1e-6
    v = np.linspace(-42.,42.,32769)
    current = (1+gc)*v + .5*freq[5]*(freq[11]*np.expm1(v)-np.expm1(-v*freq[16])/freq[11])
    i = np.arange(3329)
    q = np.ldexp(16.*(1+(i%256)/256.),i//256)-16.
    lut = np.interp(np.stack([q,-q]),current,v)
    fir = np.pad(signal.firwin(31,1/3,window=('kaiser',9)),15)
    g = np.tan(np.pi*freq[20:24]/RATE)
    return {k:np.ascontiguousarray(a,dtype='f') for k,a in dict(
        sos=sos, hpcoef=1/(1+g), hpdelta=-2*g/(1+g), sab_feedback3_lut=lut,
        constants=[freq[3]*freq[6],1/freq[6],gc*(1+p[15]),p[15],freq[10]],
        fir=fir, poly=np.pad(fir*3,(0,2)).reshape(21,3).T,
        alpha=-np.expm1(-2*np.pi*np.array([.5,2,6,15,40,120,350])/RATE),
        weights=np.zeros((7,14))).items()}


def declarations(model, host=False):
    if 'curves' in model:
        yield '#define SAB_LEARNED_CURVES 1'
    def fmt(a):
        if a.ndim == 0:
            return f'{float(a):.9e}f'
        return '{'+',\n'.join(fmt(v) for v in a)+'}'
    for name,a in model.items():
        dims = ''.join(f'[{i}]' for i in a.shape)
        if host:
            yield f'__declspec(dllexport) float {name}{dims};'
        else:
            yield f'static const float {name}{dims}={fmt(a)};'


@contextmanager
def host_kernel(template=TEMPLATE, model=None):
    # Compile only trusted packaged C in a private directory, never source from a session.
    vs = Path(os.environ.get('ProgramFiles','C:/Program Files'))/'Microsoft Visual Studio'
    env = next(vs.glob('*/*/VC/Auxiliary/Build/vcvars64.bat'),None)
    if not env:
        raise RuntimeError('Optimized feedback requires Visual Studio C++ x64 tools. Choose Original training instead.')
    with tempfile.TemporaryDirectory(prefix='sab-fit-',dir=os.environ.get('TMPDIR') or None) as tmp:
        folder = Path(tmp)
        if model is None:
            model = coefficients(SEED)
        (folder/'fit.h').write_text('\n'.join([STATE,'static float *features;',*declarations(model,True)]))
        (folder/'model.c').write_bytes(template.read_bytes())
        cmd = f'call "{env}" >nul && cl /nologo /std:c11 /O2 /LD /DSAB_FIT_HOST model.c /Fe:model.dll'
        result = subprocess.run(cmd,cwd=tmp,shell=True,capture_output=True,text=True)
        if result.returncode:
            raise RuntimeError('Cannot compile feedback validator: '+(result.stdout+result.stderr)[-600:])
        lib = ctypes.CDLL(str(folder/'model.dll'))
        try:
            buffers = {k:(ctypes.c_float*a.size).in_dll(lib,k) for k,a in model.items()}
            lib.render.argtypes = [ctypes.c_void_p,ctypes.c_int,ctypes.c_void_p]
            lib.render.restype = None
            def install(params):
                for name,a in params.items():
                    a = np.ascontiguousarray(a, dtype='f').reshape(a.shape)
                    if a.shape != model[name].shape or not np.isfinite(a).all():
                        raise ValueError('Invalid feedback coefficients.')
                    ctypes.memmove(buffers[name],a.ctypes.data,a.nbytes)
            def run(x,aux=None):
                z = np.array(x,dtype='f',order='C',copy=True)
                lib.render(z.ctypes.data,len(z),None if aux is None else aux.ctypes.data)
                if not np.isfinite(z).all():
                    raise ValueError('Unstable feedback response.')
                return z
            yield install,run
        finally:
            import _ctypes
            _ctypes.FreeLibrary(lib._handle)


def export(out,model,bank_header='',state_fields='',template=TEMPLATE):
    from .build_capture import APP
    header = (APP/'SAB_effects/Inc/SAB_capture.h').read_text(encoding='utf-8')
    first = header.index('    SAB_biquad_tst pre[')
    last = header.index('    float pre_gain;',first)
    header = header[:first]+'    Feedback3State model;\n'+header[last:]
    state = STATE.replace('} Feedback3State;',state_fields+'} Feedback3State;')
    header = header.replace('typedef struct {',state+'\n\ntypedef struct {',1)
    (out/'SAB_capture.h').write_text(header,encoding='utf-8')
    (out/'SAB_capture.c').write_bytes(template.read_bytes())
    (out/'SAB_generated_profile.h').write_text('\n'.join(declarations(model))+'\n'+bank_header,encoding='ascii')


def fit_setting(session,out,manifest,lag,check,stage,kernel,setting,rows,auto=False):
    train,tune,test = split([dict(t,setting=1) for t in rows])
    adjustable = manifest['mode'] in ('one','all')
    start = round(manifest['pre_seconds']*RATE)
    end = round((manifest['pre_seconds']+manifest['sweep_seconds'])*RATE)
    def pair(t):
        check()
        x,y = load_take(session,t['file'],lag)
        stop = min(end,len(y)-DELAY)
        if stop<=start or np.linalg.norm(y[start:stop])<1e-7:
            raise ValueError('Missing active audio in '+t['file'])
        return x[:stop+DELAY],y[start:stop].astype(float)
    install,run = kernel
    def fit():
        stage(1,'Fitting drive, clipping, tone and level…')
        # Never fit to the benchmark families. Use whole takes for internal selection.
        # Share the diode inverse and capacitor across all knob positions.
        indices = [0,2,3,6,7,8,10] if adjustable else [0,2,3,4,5,6,7,8,10,11]
        subset = [pair(t) for t in train if t['excitation'] in ('log','white','pink')]
        if not subset:
            raise ValueError('No usable sweep or broadband training recordings.')
        dev = [pair(t) for t in tune]
        def candidate(delta):
            p = SEED.copy()
            p[indices] += delta
            return coefficients(p)
        def residual(delta,rows):
            check()
            install(candidate(delta))
            return np.concatenate([(run(x)[start+DELAY::12]-y[::12])/np.linalg.norm(y[::12]) for x,y in rows])
        zero = np.zeros(len(indices))
        def jac(d):
            r = residual(d,subset)
            return np.column_stack([(residual(v,subset)-r)/.002 for v in d+.002*np.eye(len(d))])
        limit = np.array([1.,1.,2.,1.,1.5,1.5,4.5] if adjustable else [1.,1.,1.5,.7,1.,1.,1.5,1.5,3.,1.])
        result = optimize.least_squares(lambda d:residual(d,subset),zero,jac=jac,bounds=(-limit,limit),max_nfev=18)
        delta = min((zero,result.x),key=lambda d:np.linalg.norm(residual(d,dev)))
        model = candidate(delta)
        install(model)
        stage(2,'Fitting the 24 slow correction weights…')
        def gram(rows):
            matrix = np.zeros((25,25))
            for t in rows:
                x,y = pair(t)
                aux = np.empty((len(x),14),'f')
                z = run(x,aux)
                cols = []
                for index in MASK:
                    h,k = divmod(index,14)
                    alpha = float(model['alpha'][h])
                    cols.append(signal.lfilter([alpha],[1,alpha-1],aux[:,k])[start+DELAY::6])
                a = np.column_stack([*cols,(y-z[start+DELAY:])[::6]])/np.linalg.norm(y[::6])
                weight = {'stepped':.18,'decay':.35,'white':.45}.get(t['excitation'],1.)
                matrix += weight*(a.T@a)
            return matrix
        g,v = gram(train),gram(tune)
        def weights(reg):
            return np.linalg.solve(g[:-1,:-1]+reg*np.diag(g.diagonal()[:-1]+1),g[:-1,-1])
        candidates = [np.zeros(24),*(weights(r) for r in np.logspace(-8,0,17))]
        chosen = min(candidates,key=lambda w:np.r_[w,-1]@v@np.r_[w,-1])
        model['weights'].flat[MASK] = chosen
        install(model)
        if auto:
            from .auto_drive import compare
            alternative, comparison = compare(train,tune,pair,start,run,DELAY,check,stage)
            if alternative is not None:
                return alternative,comparison
        stage(3,'Checking the float32 kernel against held-out recordings…')
        scores = []
        folder = out/f'setting-{setting:04d}'
        folder.mkdir()
        for t in test:
            x,y = pair(t)
            z = np.clip(run(x)[start+DELAY:],-1.,.99999994)
            scores.append(float(np.linalg.norm(z-y)/np.linalg.norm(y)))
            if len(scores)==1:
                wavfile.write(folder/'validation.wav',RATE,np.column_stack([x[start:-DELAY],y,z,z-y]).astype('f'))
        return folder,model,scores,delta,comparison if auto else None
    result = fit()
    if len(result)==2:
        from .auto_drive import validate
        stage(3,'Checking cascade C against held-out recordings…')
        return validate(out,manifest,lag,pair,start,test,tune,*result)
    folder,model,scores,delta,comparison = result
    np.savez(folder/'feedback3.npz',**model)
    error = float(np.mean(scores))
    report = dict(method=METHOD,setting=setting,positions=manifest['points'][setting-1],loopback_lag=lag,
                  delay_samples=DELAY,nrmse=error,scores=scores,training=[t['file'] for t in train],
                  tuning=[t['file'] for t in tune],held_out=[t['file'] for t in test],
                  seed='TS808 feedback',fit_delta=delta.tolist(),validation='Host float32 C')
    if comparison:
        report['selection'] = comparison
    write_json(folder/'validation.json',report)
    return model,report


def build(session,out,manifest,cal,check,notify,progress,auto=False):
    from .build_capture import link_capture
    lag = cal.get('lag_samples')
    if (manifest.get('mode')!='fixed' or len(manifest['points'])!=1 or manifest['sample_rate']!=RATE
            or type(lag) is not int or not 0<=lag<=RATE//25):
        raise ValueError('Optimized feedback needs one fixed sound and valid 96 kHz alignment.')
    def stage(done,label):
        check()
        notify(label)
        progress(phase='staged',setting=1,settings=1,done=done,total=5,label=label)
    stage(0,'Preparing 3× feedback model…')
    with host_kernel() as kernel:
        model,report = fit_setting(session,out,manifest,lag,check,stage,kernel,1,manifest['takes'],auto)
    stage(4,'Exporting optimized Capture sources…')
    cascade = 'sections' in model
    if cascade:
        from .auto_drive import CASCADE
        export(out,model,template=CASCADE)
    else:
        export(out,model)
    error = report['nrmse']
    stage(5,'Linking optimized Capture firmware…')
    image = link_capture(out,check,'sab_cascade_lut' if cascade else 'sab_feedback3_lut')
    write_build(out,manifest,dict(effect='Capture',method=report['method'],settings=[1],image=image.name,
               sources=['SAB_capture.c','SAB_capture.h','SAB_generated_profile.h'],bytes=image.stat().st_size,
               flash_base='0x08020000',flashed=False,simulated=manifest['simulated'],nrmse=error,reports=[report],
               loopback=dict(lag_samples=lag,sample_rate=RATE,source=cal.get('source')),controls=[]))
    return image,error,1,0
