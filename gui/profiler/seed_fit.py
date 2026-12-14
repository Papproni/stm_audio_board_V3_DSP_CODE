"""Bounded filter–waveshaper fit initialized on the quietest measured takes."""
import struct
import zlib

import numpy as np
from scipy import optimize, signal

from .fixed_model import HEADER, MAGIC, RATE, load_bytes, run_numpy



def _sections(p):
    def b(kind,f,order=1):return signal.butter(order,np.exp(f),btype=kind,fs=RATE,output='sos')[0]
    def peak(f,db,q):
        w=2*np.pi*np.exp(f)/RATE; c=-2*np.cos(w); a=10**(db/40); al=np.sin(w)/(2*q)
        return np.array([1+al*a,c,1-al*a,1+al/a,c,1-al/a])/(1+al/a)
    a,f,g,c,d,h,j,e,drive,bias,amp,mix=p
    return np.stack([b('high',a),peak(f,g,.7),b('low',c)]),np.stack([b('high',d),peak(h,j,.8),b('low',e,2)]),np.exp(drive),bias,np.exp(amp),mix


def fit_curve(takes, active, budget=65, *, on_stage=lambda done,total,label: None, check=lambda: None):
    count=min(active.stop,min(len(x) for x,_ in takes)); start=min(count-1,active.start); region=slice(start,count)
    X=np.stack([x[:count] for x,_ in takes]).astype(np.float64);Y=np.stack([y[:count] for _,y in takes]).astype(np.float64); norm=np.sqrt(np.mean(Y[:,region]**2,axis=1)).clip(1e-5,None)
    lg=np.log
    initial=np.array([lg(120),lg(800),0,lg(16000),lg(30),lg(2000),0,lg(14000),lg(50),0,lg(.12),.03])
    low=np.array([lg(10),lg(70),-24,lg(900),lg(10),lg(100),-24,lg(900),lg(1),-1,lg(.0003),0])
    high=np.array([lg(2500),lg(9000),24,lg(45000),lg(1800),lg(12000),24,lg(42000),lg(2000),1,lg(5),.3])
    def error(p,indices,linear=False):
        check()
        a,b,d,bi,g,m=_sections(p); u=signal.sosfilt(a,X[indices])*d
        shaped=u if linear else (1-m)*(np.tanh(u+bi)-np.tanh(bi))+m*u
        y=g*signal.sosfilt(b,shaped)
        return ((y[:,region]-Y[indices,region])/norm[indices,None])[:,::18].ravel()
    # Fit the low-level complex response first, at a fixed nonlinear-stage drive.
    power=np.sqrt(np.mean(X[:,region]**2,axis=1)); quiet=np.flatnonzero(power<=np.quantile(power,.35))
    def linear_error(a):
        p=initial.copy(); p[:8]=a[:8]; p[10]=a[8]; return error(p,quiet,True)
    ix=[*range(8),10]
    on_stage(0,4,'Fitting low-level response')
    init=optimize.least_squares(linear_error,initial[ix],bounds=(low[ix],high[ix]),max_nfev=12,ftol=1e-4)
    initial[ix]=init.x
    indices=np.arange(len(X))
    neutral=np.array([lg(500),lg(800),0,lg(40000),lg(10.01),lg(2000),0,lg(41000),lg(50),0,lg(.12),.01])
    candidates=[]
    for i,seed in enumerate((initial,neutral),1):
        on_stage(i,4,f'Fitting nonlinear candidate {i} of 2')
        candidate=optimize.least_squares(error,seed,args=(indices,),bounds=(low,high),max_nfev=budget,ftol=1e-5)
        candidates.append(candidate)
    fit=min(candidates,key=lambda c:c.cost)
    pre,post,drive,bias,g,m=_sections(fit.x)
    # Include a lower-order model for pedals with little post-clipping filtering.
    def simple(p):
        check()
        highpass=signal.butter(1,np.exp(p[0]),btype='high',fs=RATE,output='sos')
        u=signal.sosfilt(highpass,X)*np.exp(p[1]); bias=p[2]
        y=np.exp(p[3])*(np.tanh(u+bias)-np.tanh(bias))
        return ((y[:,region]-Y[:,region])/norm[:,None])[:,::18].ravel()
    on_stage(3,4,'Fitting simpler candidate')
    small=optimize.least_squares(simple,[lg(500),lg(50),0,lg(.12)],
          bounds=([lg(10),lg(1),-1,lg(.0003)],[lg(2500),lg(2000),1,lg(5)]),max_nfev=budget)
    if small.cost < fit.cost:
        ident=np.array([1.,0,0,1,0,0]); pre=np.tile(ident,(3,1)); post=pre.copy()
        pre[0]=signal.butter(1,np.exp(small.x[0]),btype='high',fs=RATE,output='sos')[0]
        drive,bias,g,m=np.exp(small.x[1]),small.x[2],np.exp(small.x[3]),0.
    t=np.linspace(-24,24,2048); lut=(1-m)*np.tanh(t+bias)+m*t
    gain=max(1.,np.max(np.abs(lut))/1.99); lut/=gain
    payload=np.r_[drive/24,g*gain,np.r_[pre,post].ravel(),lut].astype('<f4').tobytes()
    blob=HEADER.pack(MAGIC,1,HEADER.size,RATE,6,2048,len(payload))+payload
    blob+=struct.pack('<I',zlib.crc32(blob)); load_bytes(blob)
    on_stage(4,4,'Checking held-out recordings')
    return blob


def calculate(blob,x):
    return run_numpy(load_bytes(blob),x)
