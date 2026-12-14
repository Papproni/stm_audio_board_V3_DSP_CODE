"""Train and export upstream Neural Amp Modeler WaveNet for a fixed pedal setting."""
import argparse
import json
from datetime import datetime
from pathlib import Path


RATE = 96000
TUNE = {'amplitude'}
TEST = {'multitone', 'band_noise', 'am_noise', 'bursts', 'guitar'}


def split_takes(manifest):
    fit, tune, test = [], [], []
    for t in manifest['takes']:
        if t.get('near_clipping') or t.get('near_silence') or not t.get('signal_integrity',{}).get('valid',True):
            continue
        kind = t['excitation']
        if kind in TUNE: tune.append(t)
        elif kind in TEST: test.append(t)
        elif kind in ('log','white','pink','stepped','decay'): fit.append(t)
    return fit, tune, test


def new_model():
    from nam.models.wavenet import WaveNet
    dilations = [1,2,4,8,16,32,64,128,256]
    def layer(inputs, channels, outputs, bias):
        return dict(input_size=inputs,condition_size=1,channels=channels,kernel_size=3,
                    dilations=dilations.copy(),activation='Tanh',
                    head=dict(out_channels=outputs,kernel_size=1,bias=bias))
    return WaveNet.init_from_config(dict(layers_configs=[layer(1,12,6,False),layer(12,6,1,True)],
                                       head_scale=.03,sample_rate=RATE))


def restore_model(path):
    from nam.models import init_from_nam
    return init_from_nam(json.loads(path.read_text(encoding='utf-8'))).eval()


def train_nam(session, calibration, epochs=20, *, device='auto', on_progress=lambda **state: None,
              check=lambda: None):
    try:
        import nam
    except ImportError as exc:
        raise RuntimeError('NAM dependency unavailable. Run setup_nam.bat, then restart the HTML GUI.') from exc
    import numpy as np
    import torch
    from scipy import signal
    from scipy.io import wavfile
    from .fixed_model import load_take
    from .measurement import write_json

    m=json.loads((session/'session.json').read_text(encoding='utf-8'))
    if m['mode']!='fixed' or len(m['points'])!=1 or m['sample_rate']!=RATE:
        raise ValueError('NAM requires a completed fixed-sound session at 96 kHz.')
    if not calibration.get('valid') or calibration.get('sample_rate')!=RATE or calibration.get('simulated')!=m['simulated']:
        raise ValueError('Select a matching valid 96 kHz loopback.')
    if type(epochs) is not int or not 1<=epochs<=100:
        raise ValueError('Use 1–100 whole epochs for NAM.')
    device = ('cuda' if torch.cuda.is_available() else 'cpu') if device=='auto' else device
    if device=='cpu': torch.set_num_threads(min(4,torch.get_num_threads()))
    if device=='cuda': torch.backends.cudnn.benchmark=False
    torch.manual_seed(2026)
    fit,tune,test=split_takes(m)
    if not all((fit,tune,test)):
        raise ValueError('NAM needs training, amplitude validation, and separate test takes.')
    # Use every sweep/noise/decay take and a balanced subset of the dense tone matrix.
    ordinary=[t for t in fit if t['excitation']!='stepped']; tones=[]
    for level in sorted({t['drive_dbfs'] for t in fit if t['excitation']=='stepped'}):
        group=sorted((t for t in fit if t['excitation']=='stepped' and t['drive_dbfs']==level),key=lambda t:t['frequency_hz'])
        tones.extend(group[i] for i in np.linspace(0,len(group)-1,min(24,len(group)),dtype=int))
    fit=ordinary+tones
    lag=calibration['lag_samples']
    pre=round(m['pre_seconds']*RATE)
    active=slice(pre,pre+round(m['sweep_seconds']*RATE))
    model=new_model().to(device)
    history=model.receptive_field-1
    block=2048
    rng=np.random.default_rng(2026)
    xy=[]; jobs=[]
    for t in fit:
        check(); x,y=load_take(session,t['file'],lag); k=t['excitation']
        if k=='stepped':
            low=pre+round(t['analysis_offset_seconds']*RATE)
            high=min(len(x), low+round(t['analysis_seconds']*RATE)); count=3; weight=.35
        elif k=='decay':
            low=pre; high=min(len(x),pre+round(.9*RATE)); count=8; weight=.5
        else:
            low=pre; high=min(len(x),active.stop); count=24; weight=1.
        low=max(low,history)
        if high-low<block: continue
        starts=np.linspace(low,high-block,count+1,dtype=int)
        jobs.extend((len(xy),a,b,weight) for a,b in zip(starts[:-1],starts[1:]))
        xy.append((x,y))
    if not jobs: raise ValueError('No recordings are long enough for the NAM input window.')
    validation=[load_take(session,t['file'],lag) for t in tune]
    batch=16
    batches=(len(jobs)+batch-1)//batch
    optimizer=torch.optim.AdamW(model.parameters(),lr=.002,weight_decay=.0001)
    scheduler=torch.optim.lr_scheduler.CosineAnnealingLR(optimizer,epochs,eta_min=.00012)
    def infer(net,x,target_device):
        # Feed exact causal context for each chunk, including startup silence.
        padded=np.pad(x,(history,0))
        with torch.no_grad():
            parts=[net(torch.from_numpy(padded[i:min(len(x),i+8192)+history])[None,:].to(target_device),pad_start=False)[0].cpu().numpy()
                   for i in range(0,len(x),8192)]
        return np.concatenate(parts)
    def score(net,pairs,target_device):
        return [float(np.linalg.norm((infer(net,x,target_device)-y)[active])/max(np.linalg.norm(y[active]),1e-8)) for x,y in pairs]
    best=float('inf'); state=None; best_epoch=0
    on_progress(phase='training', done=0,total=epochs*batches,epochs=epochs,batches=batches,setting=1,settings=1)
    for epoch in range(epochs):
        model.train()
        for step,subset in enumerate(np.array_split(rng.permutation(len(jobs)),batches),1):
            check(); bx=[]; by=[]; bw=[]
            for i in subset:
                j,a,b,w=jobs[i]; x,y=xy[j]; pos=int(rng.integers(a,b+1))
                bx.append(x[pos-history:pos+block]); by.append(y[pos:pos+block]); bw.append(w)
            x=torch.from_numpy(np.stack(bx)).to(device); y=torch.from_numpy(np.stack(by)).to(device)
            weights=torch.as_tensor(bw,dtype=y.dtype,device=device)
            pred=model(x,pad_start=False)
            energy=y.square().mean(dim=1).clamp_min(1e-7)
            loss=(weights*((pred-y).square().mean(dim=1)/energy)).mean()
            if not torch.isfinite(loss): raise RuntimeError('NAM fit diverged.')
            optimizer.zero_grad(set_to_none=True); loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(),3.); optimizer.step()
            on_progress(phase='training',done=epoch*batches+step,total=epochs*batches,epochs=epochs,batches=batches,setting=1,settings=1)
        scheduler.step(); model.eval()
        value=float(np.mean(score(model,validation,device)))
        if value<best:
            best=value; best_epoch=epoch+1
            state={k:v.detach().cpu().clone() for k,v in model.state_dict().items()}
    check(); on_progress(phase='checking')
    model.cpu().load_state_dict(state)
    out=session/('nam-build-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    out.mkdir()
    model.export(out,other_metadata={'sab_profile_pedal':str(m['pedal']),'sab_fixed_positions':m['points'][0]})
    restored=restore_model(out/'model.nam')
    band=signal.butter(4,[1800,5500],btype='bandpass',fs=RATE,output='sos')
    scores=[]; details=[]
    for i,t in enumerate(test):
        check(); x,y=load_take(session,t['file'],lag); z=infer(restored,x,'cpu')
        if not np.isfinite(z).all(): raise RuntimeError('Exported NAM model generated non-finite output.')
        if i==0:
            np.testing.assert_allclose(z,infer(model,x,'cpu'),rtol=1e-5,atol=2e-6)
            wavfile.write(out/'validation.wav',RATE,np.stack((x,y,z,z-y),axis=1).astype(np.float32))
        rms=lambda v: np.linalg.norm(v[active])
        band_rms=lambda v:rms(signal.sosfilt(band,v))
        value=float(rms(z-y)/max(rms(y),1e-8)); scores.append(value)
        details.append(dict(file=t['file'],excitation=t['excitation'],drive=t['drive_dbfs'],nrmse=value,
                            treble_db=float(abs(20*np.log10(max(1e-12,band_rms(z))/max(1e-12,band_rms(y)))))))
    error=float(np.mean(scores))
    write_json(out/'build.json',dict(architecture='WaveNet',model='model.nam',device=device,sample_rate=RATE,
                                    simulator=m['simulated'],epoch=best_epoch,epochs=epochs,pc_only=True,
                                    package_version=nam.__version__,receptive_field=history+1,nrmse=error,
                                    reports=[dict(setting=1,positions=m['points'][0],nrmse=error,scores=scores,
                                                  loopback_lag=lag,method='NAM WaveNet',training=[t['file'] for t in fit],
                                                  validation=[t['file'] for t in tune],validation_nrmse=best,
                                                  held_out=[t['file'] for t in test],details=details)]))
    return out,error


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('session',type=Path); ap.add_argument('loopback',type=Path)
    ap.add_argument('--epochs',type=int,default=20)
    args=ap.parse_args()
    def progress(**p):
        if p['phase']!='training' or p['done']%p['batches']==0:
            print(p,flush=True)
    print(train_nam(args.session,json.loads((args.loopback/'loopback.json').read_text(encoding='utf-8')),
                    args.epochs,on_progress=progress),flush=True)


if __name__=='__main__':
    main()
