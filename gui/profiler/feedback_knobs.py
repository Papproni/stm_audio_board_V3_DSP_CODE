"""One 3x feedback kernel, a common diode LUT and a compact adjustable parameter bank."""
from pathlib import Path
import numpy as np

from .feedback3 import RATE, MASK, METHOD, declarations, export, fit_setting, host_kernel
from .measurement import write_json
from .results import write_build


# Each anchor changes drive, clean mix, level, three first-order sections and 24 residual taps.
STAGES = (0,2,4)
TAPS = (0,1,4)


def validate_grid(grid,points):
    if (not grid.axes or grid.missing or grid.filled_cells or len(grid.cells)!=len(points)
            or grid.settings != list(range(1,len(points)+1))):
        raise ValueError('Optimized knobs need a complete grid with at least two positions. '
                         'Re-record silent, clipped or missing settings, or choose Original training.')


def pack(models):
    rows = []
    for m in models:
        shared = {k:a.copy() for k,a in m.items()}
        rows.append(np.r_[m['constants'][[0,1,4]],m['sos'][np.ix_(STAGES,TAPS)].ravel(),m['weights'].flat[MASK]])
        shared['constants'][[0,1,4]] = 0
        shared['sos'][np.ix_(STAGES,TAPS)] = 0
        shared['weights'].flat[MASK] = 0
        if len(rows)==1:
            reference = shared
        elif any(not np.array_equal(a,reference[k]) for k,a in shared.items()):
            raise ValueError('Knob models must share the feedback circuit.')
    bank = np.asarray(rows,dtype='f')
    if not np.isfinite(bank).all() or np.any(abs(bank[:,[5,8,11]])>=1):
        raise ValueError('Unstable knob coefficients.')
    return bank


def bank_source(grid,bank):
    def row(items):
        return '{'+','.join(map(str,items))+'}'
    n = len(grid.axes)
    width = max(map(len,grid.axes))
    axes = row(row(round(p*255/100) for p in axis) for axis in grid.axes)
    labels = row('"'+label+'"' for _,label,_ in grid.controls)
    header = f'''#define SAB_F3_AXES {n}U
static const char knob_labels[{n}][5] = {labels};
static const uint8_t knob_default[{n}] = {row(d for _,_,d in grid.controls)};
static const uint8_t knob_axis[{n}][{width}] = {axes};
static const uint8_t knob_sizes[{n}] = {row(map(len,grid.axes))};
static const uint16_t knob_cells[{len(grid.cells)}] = {row(grid.cells)};
static const uint8_t knob_mask[24] = {row(MASK)};
'''
    runtime = Path(__file__).with_name('feedback_controls.c.in').read_text(encoding='ascii')
    return header+'\n'.join(declarations({'sab_feedback3_bank':bank}))+'\n'+runtime


def build(session,out,manifest,cal,check,notify,progress,grid):
    from .build_capture import link_capture
    points = manifest['points']
    validate_grid(grid,points)
    lag = cal.get('lag_samples')
    if manifest['sample_rate']!=RATE or type(lag) is not int or not 0<=lag<=RATE//25:
        raise ValueError('Optimized feedback needs valid 96 kHz alignment.')
    groups = {i:[] for i in grid.settings}
    seen = set()
    for t in manifest['takes']:
        i = t['setting']
        name = Path(t['file']).name.casefold()
        if i not in groups or list(t['positions_percent'])!=list(points[i-1]) or name in seen:
            raise ValueError('Duplicate recording or mismatched knob positions.')
        groups[i].append(t)
        seen.add(name)
    controls = [dict(knob=manifest['knobs'][k],label=label,positions=axis)
                for (k,label,_),axis in zip(grid.controls,grid.axes)]
    count = len(groups)
    models,reports = [],[]
    with host_kernel() as kernel:
        for i,rows in groups.items():
            def stage(done,label):
                check()
                notify(f'Setting {i}/{count}: {label}')
                progress(phase='staged',setting=i,settings=count,done=4*(i-1)+done,total=4*count,label=label)
            stage(0,'Checking knob position…')
            try:
                model,report = fit_setting(session,out,manifest,lag,check,stage,kernel,i,rows)
            except ValueError as exc:
                raise ValueError(f'Setting {i} {points[i-1]}: {exc}') from exc
            models.append(model)
            reports.append(report)
    check()
    bank = pack(models)
    fields = '''    float target[36], current[36], coeff[7][6], gain[5], correction[7][14];
    uint8_t raw[6];
    unsigned remaining;
'''
    export(out,models[0],bank_source(grid,bank),fields)
    progress(phase='linking',setting=count,settings=count)
    notify('Linking adjustable 3× Capture…')
    image = link_capture(out,check,'sab_feedback3_bank')
    error = float(np.sqrt(np.mean([r['nrmse']**2 for r in reports])))
    write_build(out,manifest,dict(effect='Capture',method=METHOD+' · adjustable',settings=grid.settings,
               image=image.name,sources=['SAB_capture.c','SAB_capture.h','SAB_generated_profile.h'],
               bytes=image.stat().st_size,flash_base='0x08020000',flashed=False,simulated=manifest['simulated'],
               nrmse=error,reports=reports,controls=controls,bank_bytes=bank.nbytes,
               loopback=dict(lag_samples=lag,sample_rate=RATE,source=cal.get('source'))))
    return image,error,count,0
