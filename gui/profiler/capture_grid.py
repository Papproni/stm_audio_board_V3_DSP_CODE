"""Measured knob grid and compact C model-bank export."""
from itertools import product
import math
import re


class CaptureGrid:
    def __init__(self, names, usable, points=()):
        if not usable:
            raise ValueError('No setting has enough usable takes.')
        self.settings = sorted(usable)
        rows = [tuple(usable[i]) for i in self.settings]
        if (len(names) > 12 or len(set(rows)) != len(rows) or
                any(len(p) != len(names) or any(type(v) is not int or not 0 <= v <= 100 for v in p) for p in rows)):
            raise ValueError('Invalid or duplicate measured knob positions.')
        self.missing = sorted(set(map(tuple, points)) - set(rows))
        self.controls, self.axes = [], []
        used = {'LEVL', 'PRE', 'BASS', 'MID', 'TREB', 'PRES'}
        for i, name in enumerate(names):
            axis = tuple(sorted({p[i] for p in rows}))
            if len(axis) < 2:
                continue
            label = re.sub('[^A-Z0-9]', '', name.upper())[:4] or 'KNOB'
            suffix = 1
            while label in used:
                label = (re.sub('[^A-Z0-9]', '', name.upper())[:2] or 'K') + str(suffix)
                suffix += 1
            used.add(label)
            self.controls.append((i, label, round((axis[0]+axis[-1])*255/200)))
            self.axes.append(axis)
        if len(self.controls) > 6 or math.prod(map(len, self.axes)) > 1024:
            raise ValueError('Capture supports up to six varying knobs and 1,024 grid points.')
        coords = [tuple(p[i] for i, _, _ in self.controls) for p in rows]
        found = {p:i for i,p in enumerate(coords)}
        self.cells = []
        self.filled_cells = []
        for corner in product(*self.axes):
            if corner in found:
                self.cells.append(found[corner])
            else:
                near = min(range(len(rows)), key=lambda j: sum((a-b)**2 for a,b in zip(corner, coords[j])))
                self.cells.append(near)
                self.filled_cells.append(corner)

    def weights(self, positions):
        """Reference multilinear weights, with clamping to measured ranges."""
        w = [0.]*len(self.settings)
        per_axis = []
        for axis, pos in zip(self.axes, positions, strict=True):
            pos = min(axis[-1], max(axis[0], pos))
            hi = next(i for i in range(1,len(axis)) if axis[i] >= pos)
            t = (pos-axis[hi-1])/(axis[hi]-axis[hi-1])
            per_axis.append(((hi-1,1-t),(hi,t)))
        for data in product(*per_axis):
            idx, weight = 0, 1.
            for axis, (i,t) in zip(self.axes,data):
                idx = idx*len(axis)+i
                weight *= t
            w[self.cells[idx]] += weight
        return w

    def write_header(self, path, models, dynamic=None):
        def f(v):
            return f'{float(v):.9e}f'
        def row(values):
            return '{'+','.join(map(str,values))+'}'
        n = len(self.axes)
        stages, lut = len(models[0][2]), len(models[0][3])
        if len(models) != len(self.settings) or any(len(m[2]) != stages or len(m[3]) != lut for m in models):
            raise ValueError('Capture bank models must share one architecture.')
        axes = [row(round(p*255/100) for p in axis) for axis in self.axes] or ['{0}']
        entries = []
        for drive,gain,sos,curve in models:
            entries.append(row([f(drive), f(gain), row(row(map(f,r[[0,1,2,4,5]])) for r in sos), row(map(f,curve))]))
        model_data = ',\n    '.join(entries)
        dynamic_data = ''
        if dynamic is not None:
            if len(models) != 1:
                raise ValueError('Dynamic clipping currently requires a fixed knob setting.')
            alpha, delta = dynamic
            dynamic_data = (f'#define SAB_CAPTURE_DYNAMIC 1\n#define SAB_DYNAMIC_LUT {len(delta)}U\n'
                            f'#ifdef SAB_PROFILE_MODEL_DATA\nstatic const float sab_dynamic_alpha = {f(alpha)};\n'
                            f'static const float sab_dynamic_lut[SAB_DYNAMIC_LUT] = {row(map(f,delta))};\n#endif\n')
        path.write_text(f'''/* Generated fixed/adjustable Capture bank; 96 kHz only. */
#ifndef SAB_GENERATED_PROFILE_H
#define SAB_GENERATED_PROFILE_H
#include "SAB_biquad.h"
#include <stdint.h>
#define SAB_CAPTURE_CONTROLS {n}U
#define SAB_CAPTURE_CONTROL_STORAGE {max(1,n)}U
#define SAB_PROFILE_STAGES {stages}U
#define SAB_PROFILE_LUT {lut}U
#define SAB_PROFILE_COUNT {len(models)}U
#define SAB_PROFILE_CELLS {len(self.cells)}U
{dynamic_data}typedef struct {{ float drive, gain, sos[SAB_PROFILE_STAGES][5], lut[SAB_PROFILE_LUT]; }} SAB_capture_model;
#ifdef SAB_PROFILE_MODEL_DATA
static const char sab_profile_labels[SAB_CAPTURE_CONTROL_STORAGE][5] = {row('"'+label+'"' for _,label,_ in self.controls) if n else '{""}'};
static const uint8_t sab_profile_defaults[SAB_CAPTURE_CONTROL_STORAGE] = {row(d for _,_,d in self.controls) if n else '{0}'};
static const uint8_t sab_profile_axis_sizes[SAB_CAPTURE_CONTROL_STORAGE] = {row(map(len,self.axes)) if n else '{1}'};
static const uint8_t sab_profile_axes[SAB_CAPTURE_CONTROL_STORAGE][{max(map(len,self.axes),default=1)}] = {row(axes)};
static const uint16_t sab_profile_cells[SAB_PROFILE_CELLS] = {row(self.cells)};
static const SAB_capture_model sab_profile_models[SAB_PROFILE_COUNT] = {{
    {model_data}
}};
#endif
#endif
''', encoding='ascii')