"""Select fixed Capture on tuning audio before opening test WAVs."""
from pathlib import Path
import numpy as np
from scipy.optimize import least_squares
from scipy.io import wavfile
from .feedback3 import RATE, host_kernel, write_json

CASCADE = Path(__file__).with_name('capture_cascade.c.in')
# Starting point identified from StingingSun sweeps and white/pink noise.
# Log frequencies, Qs and gains; signed taps and biases are linear.
SEED = np.array([
    4.69241056,3.96252584,.04938447,.2372905,9.01918578,5.87799741,
    2.13225599,3.80361791,4.73944179,-1.14902526,8.91751141,-.91517321,
    4.6661302,.69285009,-.00811089,-.05420689,.0016864754,.79988507,
    -8.05839409,7.3714128,-.85507969,-.16451290,1.41042918,-.03740611,
    -149.75295135,-9.93183391,2.94853145,-.93779011,-6.43149549,.65557695,
    -6.13872404,.81104797,-.19427802,-19.90406198,-11.94667936,.43374730,
    -.23419047,-.86649392,.99553059])
LUT = np.tanh(np.arange(2049)/256).astype('f')


def circuit(delta,seed=SEED):
    p = seed.copy()
    # Adapt filtering, both drive stages and output; keep the recurrent loop bounded.
    p[[0,4,5,9,12,13,22]] += delta
    e = np.exp(p)
    def first(index, kind, gain=1.):
        a = np.tan(np.pi*e[index]/RATE)
        n = {'hp':[1,-1], 'lp':[a,a], 'shelf':[gain+a,a-gain]}[kind]
        return np.array(n+[0,a-1,0])/(1+a)
    def second(index, gain=None):
        a = np.tan(np.pi*e[index]/RATE)
        b, d = a/e[index+1], a*a
        n = [d,2*d,d] if gain is None else [1+b*gain+d,2*d-2,1-b*gain+d]
        return np.array(n+[2*d-2,1-b+d])/(1+b+d)
    sections = [first(0,'hp'),second(1,e[3]),first(4,'lp'),first(5,'hp'),
                first(6,'hp'),first(7,'hp'),first(8,'shelf',e[9]),second(10),second(19,e[21])]
    taps = [e[12],*p[14:18],e[18],e[13],e[22],p[23],p[24],e[25],1-np.exp(-e[26]),
            p[27],e[28],p[29],e[30],p[31],e[32],p[33],e[34],*p[35:]]
    return dict(sections=np.array(sections,'f'),drive_params=np.array(taps,'f'),sab_cascade_lut=LUT)


def choose(feedback,cascade):
    if not len(feedback) or len(feedback)!=len(cascade):
        raise ValueError('Need matching tuning takes.')
    return 'cascade' if np.isfinite(cascade).all() and np.mean(cascade)<np.mean(feedback) else 'feedback'


def compare(train,tune,pair,start,feedback,delay,check,stage):
    dev = [pair(t) for t in tune]
    def errors(run,offset):
        return [float(np.linalg.norm(np.clip(run(x)[start+offset:start+offset+len(y)],-1.,.99999994)-y)
                      /np.linalg.norm(y)) for x,y in dev]
    baseline = errors(feedback,delay)
    rows = [t for t in train if t['excitation'] in ('log','white','pink')]
    initial = np.zeros(7)
    with host_kernel(CASCADE,circuit(initial)) as (install,run):
        install(circuit(initial))
        scores = errors(run,0)
        best = initial
        if np.mean(baseline)>.01 and rows:
            data = [pair(t) for t in rows]
            def residual(delta):
                check()
                install(circuit(delta))
                return np.concatenate([(run(x)[start:start+len(y):19]-y[::19])/np.linalg.norm(y[::19])
                                       for x,y in data])
            def jac(delta):
                base = residual(delta)
                return np.column_stack([(residual(delta+step)-base)/.002 for step in np.eye(7)*.002])
            limits = np.array([1.,1.,1.,1.,2.,3.,1.])
            fitted = least_squares(residual,initial,jac=jac,bounds=(-limits,limits),max_nfev=18)
            install(circuit(fitted.x))
            candidate = errors(run,0)
            if np.mean(candidate)<np.mean(scores):
                scores,best = candidate,fitted.x
    winner = choose(baseline,scores)
    selection = dict(winner=winner,feedback=baseline,cascade=scores,
                     cascade_delta=best.tolist(),cascade_training=[t['file'] for t in rows])
    if min(np.mean(baseline),np.mean(scores))>.01:
        from .curve_fit import fit_curves
        curve_rows = rows + [t for t in train if t['excitation']=='decay']
        learned = fit_curves(curve_rows,pair,start,errors,check,stage)
        if learned is not None:
            model,values,delta = learned
            selection.update(curves=values,curve_delta=delta,
                             curve_training=[t['file'] for t in curve_rows])
            if np.mean(values)<min(np.mean(baseline),np.mean(scores)):
                selection['winner'] = 'learned curves'
                return model,selection
    return (circuit(best) if winner=='cascade' else None),selection


def validate(out,manifest,lag,pair,start,test,tune,model,selection):
    folder = out/'setting-0001'
    folder.mkdir()
    scores = []
    with host_kernel(CASCADE,model) as (install,run):
        install(model)
        for t in test:
            x,y = pair(t)
            active = slice(start,start+len(y))
            z = np.clip(run(x)[active],-1.,.99999994)
            scores.append(float(np.linalg.norm(z-y)/np.linalg.norm(y)))
            if len(scores)==1:
                wavfile.write(folder/'validation.wav',RATE,np.column_stack([x[active],y,z,z-y]).astype('f'))
    np.savez(folder/'cascade.npz',**model)
    learned = 'curves' in model
    report = dict(method='Adaptive cascade' if learned else 'Cascade drive',setting=1,positions=manifest['points'][0],loopback_lag=lag,
                  delay_samples=0,nrmse=float(np.mean(scores)),scores=scores,selection=selection,
                  training=selection['curve_training' if learned else 'cascade_training'],tuning=[t['file'] for t in tune],
                  held_out=[t['file'] for t in test],seed='StingingSun cascade',validation='Host float32 C')
    write_json(folder/'validation.json',report)
    return model,report
