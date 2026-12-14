"""Generate a 96 kHz fixed Capture kernel from a fitted feedback model."""
from pathlib import Path
import shutil
import numpy as np

from .build_capture import APP


def export_feedback(folder, sos, feedback_gain, tau_us, diode_scale, input_scale, gain, asymmetry):
    folder = Path(folder)
    sos = np.asarray(sos, dtype=np.float32)
    if (sos.shape != (7,6) or not np.isfinite(sos).all() or not np.all(sos[:,3] == 1)
            or np.any(abs(sos[:,5]) >= 1) or np.any(abs(sos[:,4]) >= 1+sos[:,5])):
        raise ValueError('Expected seven stable normalized sections.')
    if not (0 < feedback_gain <= 145 and 2 <= tau_us <= 200 and 0 < diode_scale <= .1
            and 0 < input_scale <= 2000 and 0 < gain <= 2 and abs(asymmetry) <= 2):
        raise ValueError('Out-of-range feedback parameters.')
    gc = 2*96000*tau_us*1e-6
    v = np.linspace(-36.,36.,262145)
    current = (1+gc)*v + .5*diode_scale*(np.exp(asymmetry)*np.expm1(v)-np.exp(-asymmetry)*np.expm1(-v))
    # Exact inverse of the exponent/mantissa addressing in capture_feedback.c.in.
    i = np.arange(64*13+1)
    q = np.ldexp(16.*(1+(i%64)/64.), i//64)-16.
    curves = np.interp(np.stack((q,-q)), current,v).astype(np.float32)
    if curves[0,0] != 0 or curves[1,0] != 0 or not np.all(np.diff(abs(curves),axis=1)>0):
        raise ValueError('Invalid inverse feedback lookup.')
    def fmt(x): return f'{float(x):.9e}f'
    def array(a): return '{'+','.join(map(fmt,a))+'}'
    header = ['#pragma once', f'#define SAB_FEEDBACK_CELLS {len(q)-1}U',
              f'#define SAB_FB_CAP {fmt(2*gc)}', f'#define SAB_FB_DRIVE {fmt(input_scale*feedback_gain)}',
              f'#define SAB_FB_MIX {fmt(1/input_scale)}', f'#define SAB_FB_GAIN {fmt(gain)}',
              'static const float sab_feedback_filters[7][5] = {',
              ',\n'.join(array(r[[0,1,2,4,5]]) for r in sos), '};',
              'static const float sab_feedback_lut[2][SAB_FEEDBACK_CELLS+1] = {']
    for curve in curves:
        header.append('{')
        header.extend(','.join(map(fmt,curve[j:j+8]))+',' for j in range(0,len(q),8))
        header.append('},')
    header.append('};')
    src = (APP/'SAB_effects/Inc/SAB_capture.h').read_text(encoding='utf-8')
    anchor = '    SAB_biquad_tst pre[SAB_CAPTURE_PRE_STAGES];\n    SAB_biquad_tst post[SAB_CAPTURE_POST_STAGES];'
    if src.count(anchor) != 1:
        raise ValueError('Unrecognized Capture header layout.')
    src = src.replace(anchor,'    SAB_biquad_tst filters[7];\n    float history;').replace('    float level_slew;\n','')
    (folder/'SAB_generated_profile.h').write_text('\n'.join(header)+'\n',encoding='ascii')
    (folder/'SAB_capture.h').write_text(src,encoding='utf-8')
    shutil.copyfile(Path(__file__).with_name('capture_feedback.c.in'),folder/'SAB_capture.c')
    return curves.nbytes
