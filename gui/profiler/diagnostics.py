"""Buffered steady-state and fade-out probes; ties phase to direct loopback only."""
import numpy as np

from .measurement import PRE_SECONDS, unpack

PRESETS={'Quick':(12,6),'Standard':(24,12),'Detailed':(48,18),'Precision':(96,24)}


def detail_config(data):
    name=data['name']; seconds=.25
    if 'steps_per_octave' in data:
        steps=data['steps_per_octave']; seconds=float(data['seconds'])
        if name not in (*PRESETS, 'Custom') or type(steps) is not int or not 1<=steps<=1000 or not .1<=seconds<=1.2:
            raise ValueError('Matrix: use 1–1,000 steps per octave and .1–1.2 seconds per tone.')
        return dict(name=name,steps_per_octave=steps,seconds=seconds)
    if name=='Custom':
        n,a,seconds=data['freqs'],data['amps'],float(data['seconds'])
    else:
        if name not in PRESETS: raise ValueError('Unknown matrix preset.')
        n,a=PRESETS[name]
    if type(n) is not int or type(a) is not int or not 1<=n<=96 or not 1<=a<=24 or not .1<=seconds<=1.2:
        raise ValueError('Custom matrix: 1–96 frequencies, 1–24 amplitudes, .1–1.2 seconds.')
    return dict(name=name,freqs=n,amps=a,seconds=seconds)


def diagnostic_jobs(config, band, levels):
    lo,hi=band
    if 'steps_per_octave' in config:
        steps=config['steps_per_octave']
        freqs=[lo*2**(i/steps) for i in range(int(np.ceil(steps*np.log2(hi/lo))))]
        freqs=[f for f in freqs if f<hi*(1-1e-12)]+[hi]
        drives=levels
    else:  # Existing sessions must resume with their original take numbering.
        freqs=np.geomspace(lo,hi,config['freqs'])
        drives=np.linspace(min(levels),max(levels),config['amps']) if len(set(levels))>1 else [levels[0]]
    for db in drives:
        for f in freqs:
            yield 'stepped',float(db),dict(frequency_hz=float(f),seconds=config['seconds'])
    for db in sorted({min(levels),max(levels)}):
        for f in (82,110,196,330,440,660,1000,2000,4000,8000):
            if lo<=f<=hi: yield 'decay',db,dict(frequency_hz=float(f),seconds=1.6)


def diagnostic_stimulus(kind,rate,block,db,extra):
    f,seconds=extra['frequency_hz'],extra['seconds']
    if rate!=96000 or not 20<=f<=20000 or not -80<=db<=-6.1 or kind not in ('stepped','decay'):
        raise ValueError('Invalid diagnostic tone.')
    settle=max(.04,3/f) if kind=='stepped' else 0.
    if kind=='stepped': seconds=max(seconds,5/f)
    t=np.arange(round((seconds+settle)*rate))/rate
    w=np.sin(2*np.pi*f*t)
    if kind=='decay': w*=np.exp(-t/(seconds/7))
    fade=round(.005*rate); ramp=np.sin(np.linspace(0,np.pi/2,fade))**2
    w[:fade]*=ramp; w[-fade:]*=ramp[::-1]
    q=np.round(w*10**(db/20)*8388607).astype(np.int32)
    tail=.25 if kind=='decay' else .2
    q=np.pad(q,(round(PRE_SECONDS*rate),round(tail*rate))); q=np.pad(q,(0,-len(q)%block))
    if len(q)>2*rate: raise ValueError('Diagnostic tone does not fit in the two-second buffer.')
    return np.column_stack((q,q>>8,q>>16)).astype(np.uint8).tobytes(),dict(frequency_hz=f,analysis_offset_seconds=settle,analysis_seconds=seconds,diagnostic_kind=kind)


def tone_fit(x,y,rate,f):
    t=np.arange(len(y))/rate; harmonics=np.arange(1,min(10,int(20000//f))+1)
    arg=2*np.pi*f*t[:,None]*harmonics[None,:]
    basis=np.column_stack((np.cos(arg),np.sin(arg),np.ones(len(t))))
    # Window the fit so tone-edge leakage does not masquerade as harmonics.
    weight=np.sqrt(np.hanning(len(t))); a=basis*weight[:,None]; n=len(harmonics)
    cy=np.linalg.lstsq(a,y*weight,rcond=None)[0]; cx=np.linalg.lstsq(a,x*weight,rcond=None)[0]
    Y=cy[:n]-1j*cy[n:2*n]; X=cx[:n]-1j*cx[n:2*n]
    noise=float(np.sqrt(np.mean((y-basis@cy)**2)))
    return Y,X,noise


def diagnostic_score(pcm,returned,rate,meta,calibration):
    x,y=unpack(pcm),unpack(returned)
    calibrated=bool(calibration and calibration['valid']); lag=calibration['lag_samples'] if calibrated else 0
    start=round((PRE_SECONDS+meta['analysis_offset_seconds'])*rate)
    count=round(meta['analysis_seconds']*rate); stop=min(start+count,len(y)-lag)
    a,b=x[start:stop],y[start+lag:stop+lag]; f=meta['frequency_hz']
    db=lambda z:float(20*np.log10(max(float(z),1e-12)))
    pre=y[:round(.08*rate)]; pre_noise=np.std(pre)
    if meta['diagnostic_kind']=='decay':
        data=[]; size=round(.1*rate)
        for i in range(0,len(b)-size+1,size):
            Y,X,noise=tone_fit(a[i:i+size],b[i:i+size],rate,f)
            valid=abs(Y[0])>max(noise,pre_noise)*2 and abs(X[0])>1e-7
            data.append(dict(time_seconds=(i+size/2)/rate,input_dbfs=db(abs(X[0])),return_dbfs=db(abs(Y[0])),gain_db=db(abs(Y[0])/abs(X[0])) if valid else None,harmonic_dbfs=[db(v) for v in abs(Y)],noise_dbfs=db(noise)))
        return dict(decay=data,alignment_samples=lag,pre_noise_dbfs=db(pre_noise))
    Y,X,noise=tone_fit(a,b,rate,f); valid=abs(Y[0])>max(noise,pre_noise)*2 and abs(X[0])>1e-7
    return dict(gain_db=db(abs(Y[0])/abs(X[0])) if valid else None,
                phase_degrees=float(np.angle(Y[0]/X[0],deg=True)) if valid and calibrated else None,
                thd=float(np.linalg.norm(Y[1:])/abs(Y[0])) if valid else None,
                harmonic_dbfs=[db(v) for v in abs(Y)],harmonic_phase_degrees=[float(np.angle(v*np.exp(-1j*(i+1)*np.angle(X[0])),deg=True)) if calibrated and abs(v)>max(noise,pre_noise)*2 else None for i,v in enumerate(Y)],
                fundamental_peak=float(abs(Y[0])),noise_dbfs=db(noise),pre_noise_dbfs=db(pre_noise),alignment_samples=lag)
