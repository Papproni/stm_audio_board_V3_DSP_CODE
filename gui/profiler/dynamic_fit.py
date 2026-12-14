"""Experimental envelope-conditioned clipping residual for a fixed Capture model."""
from concurrent.futures import ThreadPoolExecutor
import os

import numpy as np
from scipy import signal


def envelope(u, alpha):
    return signal.lfilter([alpha], [1., alpha-1.], np.abs(u))


def run_dynamic(model, x, alpha, delta):
    drive, gain, sos, curve = model
    a, b = np.split(sos, 2)
    u = np.clip(signal.sosfilt(a, x)*drive, -1., 1.)
    def shape(table):
        center = (table[len(table)//2-1] + table[len(table)//2])*.5
        return np.interp(u, np.linspace(-1., 1., len(table)), table)-center
    return gain*signal.sosfilt(b, shape(curve)+envelope(u, alpha)*shape(delta))


def load_dynamic(path):
    with np.load(path, allow_pickle=False) as data:
        alpha = float(data['alpha'].item())
        delta = np.asarray(data['delta'], dtype=np.float32)
    if not 0 < alpha <= 1 or delta.shape != (256,) or not np.isfinite(delta).all() or np.max(np.abs(delta)) > 2:
        raise ValueError('Invalid dynamic clipping LUT.')
    return alpha, delta


def fit_dynamic(model, training, rate, *, workers=None):
    """Fit a smooth second curve, selecting its time constant on training-only validation."""
    drive, gain, sos, curve = model
    a, b = np.split(sos, 2)
    knots = np.r_[-1., -np.geomspace(.008,.8,12), 0., np.geomspace(.008,.8,12), 1.]
    count = len(knots)
    center = count//2
    data = []
    for x,y,region,weight,validate in training:
        u = np.clip(signal.sosfilt(a, x)*drive, -1., 1.)
        pos = np.interp(u, knots, np.arange(count))
        j = np.minimum(pos.astype(int), count-2)
        q = pos-j
        base = np.interp(u, np.linspace(-1.,1.,len(curve)), curve)-(curve[len(curve)//2-1]+curve[len(curve)//2])*.5
        s = slice(region.start,region.stop,5)
        residual = y[s]-gain*signal.sosfilt(b,base)[s]
        energy = max(float(y[s]@y[s]), 1e-8)
        data.append((u,j,q,s,residual,weight/energy,validate))
    if not any(row[-1] for row in data) or all(row[-1] for row in data):
        raise ValueError('Dynamic fitting needs separate training and validation examples.')
    D = np.diff(np.eye(count),n=2,axis=0)
    reg = .002*np.eye(count)+.02*D.T@D
    zero_score = sum(w*(r@r) for _,_,_,_,r,w,v in data if v)
    static = (zero_score, np.float32(.01), np.zeros(256,dtype=np.float32))
    def candidate(seconds):
        alpha = np.float32(-np.expm1(-1/(rate*seconds)))
        xx = np.zeros_like(reg); xy = np.zeros(count); validation = []
        for u,j,q,s,r,w,v in data:
            h = envelope(u, float(alpha))
            mat = np.zeros((len(u),count)); ix = np.arange(len(u))
            mat[ix,j] = h*(1-q); mat[ix,j+1] = h*q; mat[:,center] -= h
            z = gain*signal.sosfilt(b,mat,axis=0)[s]
            if v:
                validation.append((z,r,w))
            else:
                xx += w*z.T@z; xy += w*z.T@r
        coef = np.linalg.solve(xx+reg,xy)
        # Bound the residual even for inputs outside the training distribution.
        coef = np.clip(coef-coef[center],-2.,2.)
        score = sum(w*np.linalg.norm(z@coef-r)**2 for z,r,w in validation)
        return score,alpha,np.interp(np.linspace(-1.,1.,256),knots,coef).astype(np.float32)
    time_constants = (.00015,.0005,.002,.008,.032)
    if workers is None:
        workers = min(len(time_constants),os.cpu_count() or 1)
    if workers <= 1:
        best = min((static,*map(candidate,time_constants)),key=lambda row:row[0])
    else:
        with ThreadPoolExecutor(max_workers=min(workers,len(time_constants))) as pool:
            best = min((static,*pool.map(candidate,time_constants)),key=lambda row:row[0])
    return best[1:]
