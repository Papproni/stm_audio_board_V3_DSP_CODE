"""Deterministic excitation, lossless PCM and loopback diagnostics."""
import argparse
import json
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.io import wavfile

KINDS = ('log', 'amplitude', 'multitone', 'white', 'pink', 'band_noise', 'am_noise', 'bursts', 'guitar')
PRE_SECONDS = 0.1


def automatic_signals(guitar=None):
    """Use every generated signal; add a real guitar take when supplied."""
    return KINDS if guitar else tuple(kind for kind in KINDS if kind != 'guitar')


def unpack(pcm):
    p = np.frombuffer(pcm, np.uint8).reshape(-1, 3).astype(np.int32)
    q = p[:, 0] | p[:, 1] << 8 | p[:, 2] << 16
    return ((q ^ 0x800000) - 0x800000) / 8388608.0


def stimulus(kind, rate, block, dbfs, duration, tail, low=20., high=20000., seed=2026,
             guitar=None, segment=0):
    if (kind not in KINDS or rate != 96000 or block < 1 or not -80 <= dbfs <= -6.1 or
            not 0.2 <= duration <= 1.8 or not 0.1 <= tail <= 1.7 or
            PRE_SECONDS + duration + tail > 2.00000001 or not 20 <= low < high <= 20000):
        raise ValueError('Use 96 kHz, 20–20,000 Hz, −80 to −6.1 dBFS and at most 2 s including silence.')
    n = round(duration*rate)
    t = np.arange(n)/rate
    f = np.geomspace(low, high, 10)
    if kind == 'log':
        x = signal.chirp(t, low, duration, high, method='logarithmic', phi=-90)
    elif kind == 'amplitude':
        x = np.empty(n)
        for freq, ix in zip(f, np.array_split(np.arange(n), len(f))):
            env = np.sin(np.pi * np.arange(len(ix))/len(ix))**2
            x[ix] = env*np.sin(2*np.pi*freq*np.arange(len(ix))/rate)
    elif kind == 'multitone':
        x = np.sin(2*np.pi*f[:, None]*t + (np.pi*np.arange(len(f))**2/len(f))[:, None]).sum(0)
    elif kind == 'bursts':
        u = t/duration
        env = np.select([(0.1 < u) & (u < 0.3), (0.4 < u) & (u < 0.6), (0.7 < u) & (u < 0.92)], [.15, .55, 1.])
        x = env * np.sin(2*np.pi*np.clip(400, low, high)*t)
    elif kind == 'guitar':
        if guitar is None:
            raise ValueError('Select a clean guitar DI WAV first.')
        fs, x = wavfile.read(guitar)
        if x.ndim != 1:
            raise ValueError('Import a mono DI WAV.')
        import math
        div = math.gcd(fs, rate)
        x = x.astype(float)
        if fs != rate:
            x = signal.resample_poly(x, rate//div, fs//div)
        x = x[segment*n:(segment+1)*n]
        if not len(x):
            raise ValueError('Guitar segment starts beyond the end of the file.')
        x = np.pad(x, (0,n-len(x)))
    else:
        x = np.random.default_rng(seed).standard_normal(n)
        if kind != 'white':
            freqs = np.fft.rfftfreq(n, 1/rate)
            band = (freqs >= low) & (freqs <= high)
            shape = band / np.sqrt(np.maximum(freqs, low)) if kind == 'pink' else band
            x = np.fft.irfft(np.fft.rfft(x)*shape, n=n)
        if kind == 'am_noise':
            x *= 0.5 + 0.45*np.cos(2*np.pi*5*t)
    fade = min(round(rate*.01), n//2)
    ramp = np.sin(np.linspace(0, np.pi/2, fade))**2
    x[:fade] *= ramp
    x[-fade:] *= ramp[::-1]
    peak = np.max(np.abs(x))
    if not np.isfinite(peak) or peak <= 0:
        raise ValueError('Excitation has no usable signal.')
    q = np.round(x/peak * 8388607 * 10**(dbfs/20)).astype(np.int32)
    q = np.pad(q, (round(PRE_SECONDS*rate), round(tail*rate)))
    q = np.pad(q, (0, -len(q)%block))
    return np.column_stack((q, q >> 8, q >> 16)).astype(np.uint8).tobytes()


def bode_grid(mode, step, band):
    low, high = map(float, band)
    if not 20 <= low < high <= 20000:
        raise ValueError('Bode frequency range must be within 20–20,000 Hz.')
    if mode == 'log' and type(step) is int and 1 <= step <= 240:
        frequencies = low*2**(np.arange(int(np.ceil(step*np.log2(high/low))))/step)
    elif mode == 'hz' and type(step) in (float,int) and 1 <= step <= 1000:
        frequencies = np.arange(low, high, step)
    else:
        raise ValueError('Use 1–240 points per octave or a 1–1,000 Hz step.')
    return np.r_[frequencies[frequencies < high*(1-1e-12)], high]


def analyze_pair(x, y, rate, calibration=False, response_grid=None):
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    if x.ndim != 1 or x.shape != y.shape or len(x) < rate//4 or not np.isfinite([x,y]).all():
        raise ValueError('Expected finite mono input/output arrays with equal length.')
    rms = lambda t: float(np.sqrt(np.mean(t*t)))
    db = lambda v: float(20*np.log10(max(v, 1e-12)))
    pre = y[:round(.08*rate)]
    dc = np.mean(pre)
    z = y-dc
    noise = rms(pre-dc)
    peak = np.max(np.abs(y))
    c = signal.correlate(z, x, method='fft')[len(x)-1:len(x)+round(.04*rate)]
    lag = int(np.argmax(np.abs(c)))
    # Only loopback alignment is used for calibration correction. Pedal delay is data.
    a, b = (x[:-lag], z[lag:]) if lag else (x, z)
    active = np.abs(a) > np.max(np.abs(a))*.01
    ar, br = (rms(a[active]), rms(b[active])) if active.any() else (0.,0.)
    corr = float(np.dot(a, b)/max(np.linalg.norm(a)*np.linalg.norm(b), 1e-20))
    reasons = []
    if ar < 1e-6 or br < max(1e-5, noise*4):
        reasons.append('insufficient return or disconnected cable')
    if peak >= .995:
        reasons.append('ADC clipping or inadequate headroom')
    if calibration and (abs(corr) < .7 or lag == len(c)-1):
        reasons.append('loopback waveform not sufficiently correlated or delay at search limit')
    summary = dict(valid=not reasons, reasons=reasons, lag_samples=lag, lag_ms=1000*lag/rate,
                   dc_fs=float(dc), noise_dbfs=db(noise), peak_dbfs=db(peak), gain_db=db(br/max(ar,1e-12)), correlation=corr)
    A, B = np.fft.rfft(a), np.fft.rfft(b)
    f = np.fft.rfftfreq(len(a), 1/rate)
    floor = max(np.max(np.abs(A))**2*1e-6, 1e-20)
    h = B*A.conj()/(np.abs(A)**2+floor)
    if response_grid is None:
        ix = np.searchsorted(f, np.geomspace(35, 18500, 80)).clip(1,len(f)-1)
    else:
        bin_hz = rate/len(a)
        ix = np.unique(np.rint(response_grid/bin_hz).astype(int))
        # Do not publish interpolated points or bins outside the requested band.
        if len(ix):
            ix = ix[(ix>0)&(ix<len(f))]
            ix = ix[(f[ix]>=response_grid[0])&(f[ix]<=response_grid[-1])]
    good = np.abs(A[ix])**2 > floor*10
    ix = ix[good]
    return summary, dict(frequency_hz=f[ix].tolist(), magnitude_db=(20*np.log10(np.maximum(np.abs(h[ix]),1e-12))).tolist(),
                         phase_deg=(np.angle(h[ix])*180/np.pi).tolist(), fft_bin_hz=rate/len(a))


def analyze_session(folder, calibration=False):
    folder = Path(folder)
    session = json.loads((folder/'session.json').read_text(encoding='utf-8'))
    bode = session.get('bode') if calibration else None
    grid = bode_grid(bode['mode'],bode['step'],session['frequency_hz']) if bode else None
    rows = []
    for take in session['takes']:
        path = folder / Path(take['file']).name
        fs, y = wavfile.read(path)
        if fs != session['sample_rate'] or y.ndim != 2 or y.shape[1] != 2 or y.dtype != np.int32:
            raise ValueError(f'Not a matched packed PCM24 profiler WAV: {path.name}')
        summary, response = analyze_pair(*(y.T / 2147483648.), fs, calibration, grid)
        rows.append(dict(file=path.name, drive_dbfs=take['drive_dbfs'], **summary, response=response))
    if not rows:
        raise ValueError('No takes in this session.')
    valid = [r for r in rows if r['valid']]
    result = dict(schema_version=1, kind='loopback' if calibration else 'pedal',
                  sample_rate=session['sample_rate'], simulated=session['simulated'], takes=rows)
    if calibration:
        if bode: result['bode'] = dict(bode, frequency_hz=session['frequency_hz'])
        levels = sorted(valid, key=lambda a:a['drive_dbfs'])
        median = float(np.median([r['gain_db'] for r in levels[:-1] or levels])) if levels else None
        linear = [r for r in levels if abs(r['gain_db'] - median) <= 1.0]
        result.update(valid=len(linear) >= 2 and max(r['lag_samples'] for r in linear)-min(r['lag_samples'] for r in linear) <= 2,
                      tested_limit_dbfs=max((r['drive_dbfs'] for r in linear), default=None),
                      voltage_calibrated=False, repeatability_measured=False,
                      lag_samples=int(round(np.median([r['lag_samples'] for r in linear]))) if linear else None)
    return result


def write_json(path, data):
    path = Path(path)
    temp = path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(data, indent=2, allow_nan=False), encoding='utf-8')
    temp.replace(path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--loopback', action='store_true')
    parser.add_argument('--output', type=Path, help='Write a JSON report without changing any source take')
    args = parser.parse_args()
    report = analyze_session(args.folder, args.loopback)
    if args.output:
        write_json(args.output, report)
    print(json.dumps({**report, 'takes': [{k:v for k,v in row.items() if k != 'response'} for row in report['takes']]}, indent=2))