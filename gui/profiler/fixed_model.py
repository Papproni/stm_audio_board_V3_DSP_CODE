"""Fixed-sound 96 kHz filter/LUT trainer and versioned binary interchange."""
import argparse
import json
from pathlib import Path
import struct
import zlib

import numpy as np
from scipy import signal
from scipy.io import wavfile
import torch
from torch import nn
from torchaudio.functional import lfilter

RATE = 96000
REFLECTION_LIMIT = .99999
HEADER = struct.Struct('<4sHHIHHI')
MAGIC = b'SABP'
LUT_SIZES = (128, 256, 512, 1024, 2048)


class FixedModel(nn.Module):
    def __init__(self, stages=4, resolution=256):
        super().__init__()
        if not 2 <= stages <= 36 or resolution not in LUT_SIZES:
            raise ValueError('Unsupported stage count or LUT size.')
        self.filters = nn.ParameterList(nn.Parameter(torch.zeros(5)) for _ in range(stages))
        self.table = nn.Parameter(torch.tanh(torch.linspace(-1, 1, resolution)*3))
        self.log_drive = nn.Parameter(torch.tensor(2.0))
        self.log_gain = nn.Parameter(torch.tensor(-1.6))

    def coefficients(self):
        rows = []
        for p in self.filters:
            k1, k2 = torch.tanh(p[3:])*REFLECTION_LIMIT
            a1, a2 = k1*(1+k2), k2
            b0, b1, b2 = torch.tensor([1.,0.,0.], device=p.device) + torch.tanh(p[:3])*2
            rows.append(torch.stack([b0,b1,b2,torch.ones_like(a1),a1,a2]))
        return torch.stack(rows)

    def forward(self, x):
        rows = self.coefficients()
        split = len(rows)//2
        for row in rows[:split]:
            x = lfilter(x,row[3:].contiguous(),row[:3].contiguous(),clamp=False)
        pos = ((x * self.log_drive.clamp(-4,8).exp()).clamp(-1,1)+1)*((len(self.table)-1)/2)
        i = pos.long().clamp(max=len(self.table)-2)
        curve = self.table.clamp(-2,2)
        m = len(curve)//2
        center = (curve[m-1]+curve[m])*.5
        x = curve[i]+(pos-i)*(curve[i+1]-curve[i])-center
        for row in rows[split:]:
            x = lfilter(x,row[3:].contiguous(),row[:3].contiguous(),clamp=False)
        return x*self.log_gain.clamp(-8,2).exp()


def export_bytes(model):
    with torch.no_grad():
        rows = model.coefficients().cpu().numpy()
        table = model.table.clamp(-2,2).cpu().numpy()
        gains = np.array([model.log_drive.clamp(-4,8).exp().item(), model.log_gain.clamp(-8,2).exp().item()])
    floats = np.r_[gains, rows.ravel(), table].astype('<f4').tobytes()
    header = HEADER.pack(MAGIC, 1, HEADER.size, RATE, len(rows), len(table), len(floats))
    blob = header+floats
    data = blob + struct.pack('<I', zlib.crc32(blob))
    load_bytes(data)
    return data


def load_bytes(blob):
    if len(blob) < HEADER.size+4:
        raise ValueError('Truncated profile.')
    magic, version, header_size, rate, count, lut, payload = HEADER.unpack_from(blob)
    if (magic, version, header_size, rate) != (MAGIC, 1, HEADER.size, RATE) or not 2 <= count <= 36 or lut not in LUT_SIZES:
        raise ValueError('Unsupported SABP profile.')
    if payload != (2+6*count+lut)*4 or len(blob) != HEADER.size+payload+4:
        raise ValueError('Invalid payload length.')
    if zlib.crc32(blob[:-4]) != struct.unpack_from('<I',blob,len(blob)-4)[0]:
        raise ValueError('Profile CRC mismatch.')
    drive, gain, *data = np.frombuffer(blob, '<f4', offset=HEADER.size, count=payload//4)
    rows = np.array(data[:6*count]).reshape(-1,6)
    table = np.array(data[6*count:])
    if (not np.isfinite(data).all() or not 0 < drive <= 3000 or not 0 < gain <= 8 or max(abs(table)) > 2 or
            not np.all(rows[:,3]==1) or np.any(abs(rows[:,5])>=1) or
            np.any(abs(rows[:,4])>=1+rows[:,5])):
        raise ValueError('Invalid, non-finite or unstable model parameters.')
    return drive, gain, rows, table


def run_numpy(coefs, x):
    drive, gain, rows, table = coefs
    split = len(rows)//2
    x = signal.sosfilt(rows[:split],x)*drive
    x = np.interp(x,np.linspace(-1,1,len(table)),table) - (table[len(table)//2-1] + table[len(table)//2])*.5
    return signal.sosfilt(rows[split:],x)*gain


def write_c_header(path, coefs):
    drive, gain, rows, table = coefs
    def c(v):
        return f'{float(v):.9e}f'
    data = ',\n    '.join('{'+', '.join(c(v) for v in row[[0,1,2,4,5]])+'}' for row in rows)
    lut = ',\n    '.join(', '.join(c(v) for v in table[i:i+8]) for i in range(0,len(table),8))
    path.write_text(f'''/* Generated SABP v1 fixed profile; 96 kHz only. */
#ifndef SAB_GENERATED_PROFILE_H
#define SAB_GENERATED_PROFILE_H
#include "SAB_biquad.h"
#define SAB_PROFILE_STAGES {len(rows)}U
#define SAB_PROFILE_LUT {len(table)}U
static const float sab_profile_sos[SAB_PROFILE_STAGES][5] = {{
    {data}
}};
static const float sab_profile_lut[SAB_PROFILE_LUT] = {{
    {lut}
}};
static const float sab_profile_drive = {c(drive)};
static const float sab_profile_gain = {c(gain)};
typedef struct {{ SAB_biquad_tst stages[SAB_PROFILE_STAGES]; }} SAB_generated_profile_tst;
static inline void SAB_generated_profile_reset(SAB_generated_profile_tst *self)
{{
    for (unsigned i = 0; i < SAB_PROFILE_STAGES; ++i) {{
        const float *p = sab_profile_sos[i];
        self->stages[i] = (SAB_biquad_tst){{p[0],p[1],p[2],p[3],p[4],0,0}};
    }}
}}
static inline void SAB_generated_profile_process(SAB_generated_profile_tst *self, float *buffer, unsigned n)
{{
    for (unsigned k = 0; k < SAB_PROFILE_STAGES/2; ++k)
        SAB_biquad_process_block(&self->stages[k],buffer,buffer,n);
    const float center = .5f*(sab_profile_lut[SAB_PROFILE_LUT/2-1] + sab_profile_lut[SAB_PROFILE_LUT/2]);
    for (unsigned i = 0; i < n; ++i) {{
        const float x = buffer[i]*sab_profile_drive;
        const float u = (((x >= -1.0f) ? ((x <= 1.0f) ? x : 1.0f) : -1.0f)+1.0f)*((SAB_PROFILE_LUT-1)*.5f);
        unsigned j = (unsigned)u;
        if (j >= SAB_PROFILE_LUT-1) j = SAB_PROFILE_LUT-2;
        buffer[i] = sab_profile_lut[j]+(u-j)*(sab_profile_lut[j+1]-sab_profile_lut[j])-center;
    }}
    for (unsigned k = SAB_PROFILE_STAGES/2; k < SAB_PROFILE_STAGES; ++k)
        SAB_biquad_process_block(&self->stages[k],buffer,buffer,n);
    for (unsigned i = 0; i < n; ++i) buffer[i] *= sab_profile_gain;
}}
#endif
''', encoding='ascii')


def load_take(folder, name, lag):
    rate, pcm = wavfile.read(folder/Path(name).name)
    if rate!=RATE or pcm.ndim!=2 or pcm.shape[1]!=2 or pcm.dtype!=np.int32:
        raise ValueError('Need 96 kHz paired PCM24 takes.')
    x,y = pcm.T.astype(np.float32)/2147483648.0
    y -= y[:7680].mean()
    if lag:
        x,y = x[:-lag],y[lag:]
    return x,y


def loss_fn(pred, ref, spec=False):
    gain = ref.square().mean().clamp_min(1e-8)
    loss = (pred-ref).square().mean()/gain
    if spec:
        for n in (256,1024):
            w = torch.hann_window(n,device=pred.device)
            a = torch.stft(pred,n,n//4,window=w,return_complex=True).abs()
            b = torch.stft(ref,n,n//4,window=w,return_complex=True).abs()
            loss += .1*(a-b).abs().mean()/b.mean().clamp_min(1e-6)
    return loss


def balanced_loss(pred, ref, noise, spectral=True):
    floor = (noise[:, None].square()*64).clamp_min(1e-10)
    e = (pred-ref).square()
    scale = torch.maximum(ref.square().mean(-1, keepdim=True), floor)
    esr = (e.mean(-1,keepdim=True)/scale).mean()
    local = ref.unfold(-1,1920,960).square().mean(-1)
    err = e.unfold(-1,1920,960).mean(-1)
    esr = .25*esr+.75*(err/torch.maximum(local, floor)).mean()
    if not spectral:
        return esr
    spec = pred.new_zeros(())
    for n in (256,1024,4096):
        w = torch.hann_window(n,device=pred.device,dtype=pred.dtype)
        a = torch.stft(pred,n,n//4,window=w,return_complex=True).abs()
        b = torch.stft(ref,n,n//4,window=w,return_complex=True).abs()
        f = (noise[:,None,None]*n**.5*8).clamp_min(1e-6)
        spec += .5*(torch.log1p(a/f)-torch.log1p(b/f)).abs().mean()
        for low,high in ((20,250),(250,1000),(1000,4000),(4000,8000),(8000,20000)):
            i,j=(int(np.ceil(v*n/RATE)) for v in (low,high))
            if j<=i: continue
            da=a[:,i:j].square().mean(1,keepdim=True);db=b[:,i:j].square().mean(1,keepdim=True)
            spec += .1*(torch.log1p(da/f.square())-torch.log1p(db/f.square())).abs().mean()
    return esr+.06*spec/3


def train(args, progress=None, check=lambda: None, on_steps=lambda done,total,epochs,batches: None):
    from .measurement import analyze_session, write_json
    manifest = json.loads((args.session/'session.json').read_text(encoding='utf-8'))
    cal = getattr(args, 'calibration', None)
    if cal is None:
        cal = analyze_session(args.loopback, calibration=True) if args.loopback else manifest.get('calibration')
    if cal is None:
        raise ValueError('Select a valid direct OUT1 → IN2 loopback.')
    if (not cal['valid'] or cal['simulated'] != manifest['simulated'] or cal['sample_rate'] != RATE
            or type(cal['lag_samples']) is not int or not 0 <= cal['lag_samples'] <= RATE//25):
        raise ValueError('Need a valid loopback of the same real/demo type.')
    selected = getattr(args, 'setting', None)
    takes = [t for t in manifest['takes'] if not t.get('near_clipping') and not t.get('near_silence')
             and t.get('signal_integrity', {}).get('valid', True) and (selected is None or t['setting'] == selected)]
    if len(takes)<3 or len({tuple(t['positions_percent']) for t in takes})!=1:
        raise ValueError('Need at least three usable takes at one fixed setting.')
    held = next((t for t in takes if t['file']==args.hold_out), None) if args.hold_out else next(
        (t for t in takes if t.get('excitation') == 'guitar'), takes[len(takes)//2])
    if held is None:
        raise ValueError('Held-out file is not a valid take.')
    lag = cal['lag_samples']
    pairs = [load_take(args.session,t['file'],lag) for t in takes if t is not held]
    xval,yval=load_take(args.session,held['file'],lag)
    if any(len(x)<12000 for x,y in pairs):
        raise ValueError('Training takes too short.')
    args.out.mkdir(parents=True,exist_ok=False)
    torch.manual_seed(0)
    torch.set_num_threads(1)
    m=FixedModel(args.stages,args.lut).to(args.device)
    if getattr(args, 'mute', False):
        with torch.no_grad():
            m.table.zero_()
    else:
        with torch.no_grad():
            m.log_drive.fill_(4.0)
            peak = np.median([np.max(np.abs(y)) for _, y in pairs])
            m.log_gain.fill_(np.log(np.clip(peak, .001, 2.)))
    if args.seed_model:
        seed = json.loads(args.seed_model.read_text(encoding='utf-8'))
        rows = np.asarray(seed['pre_sos']+seed['post_sos'])
        if seed['sample_rate'] != RATE or len(seed['pre_sos']) != args.stages//2 or len(rows) != args.stages:
            raise ValueError('Seed model must have the same rate and pre/post stage counts.')
        with torch.no_grad():
            for row, p in zip(rows,m.filters):
                k2=row[5]
                params=np.r_[(row[:3]-[1,0,0])/2, [row[4]/(1+k2)/REFLECTION_LIMIT,k2/REFLECTION_LIMIT]]
                p.copy_(torch.as_tensor(np.arctanh(np.clip(params,-.99999,.99999)),device=args.device))
            m.table.copy_(torch.tanh(torch.linspace(-8,8,args.lut,device=args.device)+seed['bias']))
            m.log_drive.fill_(np.log(seed['drive']/8))
            m.log_gain.fill_(np.log(seed['gain']))
    opt=torch.optim.Adam(m.parameters(),lr=args.lr)
    use_balanced = getattr(args, 'balanced', False)
    floors = [float(np.std(y[:max(1, int(.08*RATE)-lag)])) for _,y in pairs]

    def training_score():
        with torch.no_grad():
            c = load_bytes(export_bytes(m))
            if use_balanced:
                return float(np.mean([float(balanced_loss(torch.from_numpy(run_numpy(c,x))[None,:],
                    torch.from_numpy(y)[None,:], torch.tensor([floor]),spectral=False)) for (x,y),floor in zip(pairs,floors)]))
            return float(np.mean([np.mean((run_numpy(c,x)-y)**2)/max(np.mean(y*y),1e-8) for x,y in pairs]))

    best = training_score()
    best_weights = {key:value.detach().clone() for key,value in m.state_dict().items()}
    epochs = getattr(args, 'epochs', None) if not getattr(args, 'mute', False) else None
    batch = min(6, len(pairs))
    batches_per_epoch = (len(pairs)+batch-1)//batch
    steps = args.steps if epochs is None else epochs*batches_per_epoch
    interval = 10 if epochs is None else batches_per_epoch
    on_steps(0,steps,epochs,batches_per_epoch)
    for step in range(steps):
        check()
        chunks=[]; noise=[]
        # Rotate batches through every training take rather than training on a fixed subset.
        first = step*batch if epochs is None else (step%batches_per_epoch)*batch
        count = batch if epochs is None else min(batch,len(pairs)-first)
        for j in range(count):
            k = (first+j)%len(pairs)
            x,y = pairs[k]; noise.append(floors[k])
            # Include 2048 real preceding samples for the IIR state warm-up.
            end=min(len(x)-8192, int(.7*RATE))
            start=4096 + (step*7919 % max(1,end-4096))
            chunks.append((x[start:start+8192],y[start:start+8192]))
        x,y=(torch.from_numpy(np.stack(a)).to(args.device) for a in zip(*chunks))
        opt.zero_grad()
        pred=m(x)[:,2048:]
        fit_loss = balanced_loss(pred,y[:,2048:],torch.tensor(noise,device=args.device)) if use_balanced else loss_fn(pred,y[:,2048:],spec=True)
        loss=fit_loss+.01*m.table.diff(n=2).square().mean()
        if not torch.isfinite(loss):
            raise RuntimeError('Model fit diverged.')
        loss.backward()
        torch.nn.utils.clip_grad_norm_(m.parameters(),1.)
        opt.step()
        on_steps(step+1,steps,epochs,batches_per_epoch)
        if (step+1)%interval==0 or step+1==steps:
            score = training_score()
            if score < best:
                best = score
                best_weights = {key:value.detach().clone() for key,value in m.state_dict().items()}
            if progress:
                progress(f'Training Capture: {step+1}/{steps} steps…' if epochs is None else
                         f'Training Capture: epoch {(step+1)//batches_per_epoch}/{epochs} ({step+1}/{steps} steps)…')
            else:
                print(f'{step+1}/{steps} batch={loss.item():.4f} full-train={score:.4f}', flush=True)
    m.load_state_dict(best_weights)
    blob=export_bytes(m)
    (args.out/'model.sabp').write_bytes(blob)
    coefs=load_bytes((args.out/'model.sabp').read_bytes())
    write_c_header(args.out/'SAB_generated_profile.h',coefs)
    pred=run_numpy(coefs,xval)
    with torch.no_grad():
        torch_pred=m(torch.from_numpy(xval).to(args.device)[None,:])[0].cpu().numpy()
    if not np.allclose(pred,torch_pred,atol=2e-4,rtol=1e-3):
        raise RuntimeError('Export does not match the PyTorch prediction.')
    mute = bool(getattr(args, 'mute', False))
    nrmse=None if mute else float(np.linalg.norm(pred-yval)/max(np.linalg.norm(yval),1e-12))
    wavfile.write(args.out/'validation.wav',RATE,np.stack([xval,yval,pred,yval-pred],axis=1).astype(np.float32))
    report=dict(pedal=manifest['pedal'],positions=held['positions_percent'],held_out=held['file'], nrmse=nrmse,
                rate=RATE,loopback_lag=lag,simulated=manifest['simulated'],target_benchmark=None,
                wav_channels=['input','physical return','model','error'])
    report.update(training_steps=steps, epochs=epochs,training=[] if mute else [t['file'] for t in takes if t is not held])
    write_json(args.out/'validation.json',report)
    if progress is None:
        print(json.dumps(report,indent=2))
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('session',type=Path)
    parser.add_argument('loopback',type=Path)
    parser.add_argument('out',type=Path,help='New directory for the profile and validation')
    parser.add_argument('--stages',type=int,default=4)
    parser.add_argument('--lut',type=int,default=256,choices=LUT_SIZES)
    parser.add_argument('--steps',type=int,default=60)
    parser.add_argument('--device',default='cpu')
    parser.add_argument('--hold-out')
    parser.add_argument('--seed-model',type=Path,help='Optional prior fixed SOS+tanh fit; do not use one trained on the holdout')
    parser.add_argument('--lr',type=float,default=.004)
    args=parser.parse_args()
    if args.steps < 1 or not 0 < args.lr <= .05:
        parser.error('Use positive steps and a learning rate in (0, 0.05].')
    train(args)