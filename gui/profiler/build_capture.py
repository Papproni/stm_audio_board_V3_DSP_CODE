"""Train a fixed sound and build an isolated SABv3 DSP update image."""
import json
from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
from types import SimpleNamespace

from .measurement import analyze_session, write_json
from .results import write_build
from .capture_grid import CaptureGrid

HERE = Path(__file__).resolve().parent
APP = Path(os.environ.get('SAB_DSP_APP', HERE.parents[1]/'SABV3_APP'/'sabv3_')).resolve()


def settings_available(manifest):
    groups = {}
    for t in manifest['takes']:
        if t.get('near_clipping') or t.get('near_silence') or not t.get('signal_integrity', {}).get('valid', True):
            continue
        groups.setdefault(t['setting'], []).append(t)
    return {i: tuple(takes[0]['positions_percent']) for i, takes in groups.items()
            if len(takes) >= 3 and len({tuple(t['positions_percent']) for t in takes}) == 1}


def build_environment(debug):
    rule = (debug/'Core'/'Src'/'subdir.mk').read_text(encoding='utf-8')
    match = re.search(r'Toolchain: GNU Tools for STM32 \(([^)]+)\)', rule)
    if not match:
        raise ValueError('Cannot identify the toolchain for the generated Debug build.')
    make = shutil.which('make')
    gcc = shutil.which('arm-none-eabi-gcc')
    if not (make and gcc):
        root = Path(os.environ.get('SAB_CUBEIDE_ROOT', 'C:/ST'))
        for plugins in sorted(root.glob('STM32CubeIDE_*/STM32CubeIDE/plugins'), reverse=True):
            compilers = sorted(plugins.glob(f'*gnu-tools*{match[1]}*.win32_*/tools/bin/arm-none-eabi-gcc.exe'))
            makes = sorted(plugins.glob('*.make.win32_*/tools/bin/make.exe'), reverse=True)
            if compilers and makes:
                gcc, make = str(compilers[0]), str(makes[0])
                break
    if not (make and gcc):
        raise RuntimeError(f'Install the CubeIDE {match[1]} toolchain or set SAB_CUBEIDE_ROOT.')
    env = os.environ.copy()
    env['PATH'] = os.pathsep.join((str(Path(make).parent), str(Path(gcc).parent), env['PATH']))
    return make, Path(gcc).parent/'arm-none-eabi-nm', env


def export_capture_sources(out):
    """Keep the exact runtime and interface compiled into this build."""
    if not (out/'SAB_generated_profile.h').is_file():
        raise ValueError('Generate the Capture model data before exporting sources.')
    text = (APP/'SAB_effects'/'Inc'/'SAB_capture.h').read_text(encoding='utf-8')
    anchor = '    SAB_biquad_tst pre[SAB_CAPTURE_PRE_STAGES];\n    SAB_biquad_tst post[SAB_CAPTURE_POST_STAGES];'
    if text.count(anchor) != 1:
        raise RuntimeError('Unexpected Capture state declaration in DSP sources.')
    state = """    SAB_biquad_tst filters[SAB_PROFILE_STAGES];
    SAB_capture_model target;
    float drive, gain, lut[SAB_PROFILE_LUT];
#ifdef SAB_CAPTURE_DYNAMIC
    float clip_envelope;
#endif
    uint8_t raw[SAB_CAPTURE_CONTROL_STORAGE];
    unsigned remaining;"""
    c, h = out/'SAB_capture.c', out/'SAB_capture.h'
    shutil.copyfile(HERE/'capture_grid_runtime.c.in', c)
    h.write_text(text.replace(anchor, state).replace('    float level_slew;\n', '').replace(
        '#include "SAB_biquad.h"', '#include "SAB_generated_profile.h"'), encoding='utf-8')
    return c, h


def build_capture(session, loopback, notify, stop, *, saved_loopback=None, mute_settings=(), fitted_models=None,
                  balanced=False, staged=False, feedback3=False, auto_drive=False, epochs=None, fit_budget=65, on_progress=lambda **state: None):
    def check():
        if stop.is_set():
            raise InterruptedError('Capture build cancelled; no firmware was flashed.')

    from .fixed_model import RATE, load_bytes, train
    manifest = json.loads((session/'session.json').read_text(encoding='utf-8'))
    usable = settings_available(manifest)
    names = manifest.get('knobs', [f'K{i+1}' for i in range(len(next(iter(usable.values()), ())))])
    grid = CaptureGrid(names, usable, manifest.get('points', ()))
    cal = analyze_session(loopback, calibration=True) if loopback else (saved_loopback or manifest.get('calibration'))
    if not cal or not cal.get('valid') or cal.get('sample_rate') != RATE or cal.get('simulated') != manifest['simulated']:
        raise ValueError('Select a valid 96 kHz direct OUT1 → IN2 loopback of the same real/demo type.')
    out = session/('capture-build-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    out.mkdir()
    if auto_drive and manifest['mode']!='fixed':
        raise ValueError('Auto drive needs a fixed capture.')
    if feedback3 or auto_drive:
        if manifest['mode'] in ('one','all'):
            from .feedback_knobs import build as build_knobs
            if staged or balanced or epochs is not None or fitted_models or mute_settings:
                raise ValueError('Select only optimized feedback for adjustable captures.')
            return build_knobs(session,out,manifest,cal,check,notify,on_progress,grid)
        from .feedback3 import build
        if staged or balanced or epochs is not None or fitted_models or mute_settings or list(usable) != [1]:
            raise ValueError('Select only optimized feedback for one usable fixed sound.')
        return build(session,out,manifest,cal,check,notify,on_progress,auto=auto_drive)
    reports, models = [], []
    dynamic = None
    if fitted_models is not None and set(fitted_models) != set(grid.settings):
        raise ValueError('Provide a fitted model for every usable setting.')
    for i, setting in enumerate(grid.settings, 1):
        check()
        prefix = f'Setting {i}/{len(grid.settings)}'
        def progress(phase, **state):
            on_progress(phase=phase, setting=i, settings=len(grid.settings), **state)
        progress('preparing')
        model_dir = out/f'setting-{setting:04d}'
        if staged and fitted_models is None and len(grid.settings)==1 and setting not in mute_settings:
            from .seed_fit import fit_curve, calculate
            from .fixed_model import load_take, RATE
            import numpy as np
            from scipy.io import wavfile
            takes=[t for t in manifest['takes'] if t['setting']==setting and not t.get('near_clipping') and not t.get('near_silence') and t.get('signal_integrity',{}).get('valid',True)]
            families={'log','amplitude','pink','white','stepped','decay'}
            fit=[t for t in takes if t['excitation'] in families]
            held=[t for t in takes if t['excitation'] not in families]
            if len(fit)<2 or not held: raise ValueError('Staged model needs training takes and a separate test family.')
            # Bound cost and retain coverage across excitation type and drive level.
            fit=sorted(fit,key=lambda t:(t['excitation'],t['drive_dbfs'],t['file']))
            fit=[fit[i] for i in np.linspace(0,len(fit)-1,min(len(fit),30),dtype=int)]
            lag=cal['lag_samples']; pairs=[load_take(session,t['file'],lag) for t in fit]
            start=round(manifest['pre_seconds']*RATE); end=start+round(manifest['sweep_seconds']*RATE)
            notify(f'{prefix}: fitting measured linear and nonlinear response…')
            blob=fit_curve(pairs,slice(start,end),budget=fit_budget,check=check,
                           on_stage=lambda done,total,label: progress('staged',done=done,total=total,label=label)); check(); model_dir.mkdir()
            (model_dir/'model.sabp').write_bytes(blob)
            scores=[]
            for t in held:
                check(); x,y=load_take(session,t['file'],lag); z=calculate(blob,x); s=slice(start,end)
                scores.append(float(np.linalg.norm((z-y)[s])/max(1e-12,np.linalg.norm(y[s]))))
                if len(scores)==1:
                    wavfile.write(model_dir/'validation.wav',RATE,np.stack((x,y,z,z-y),axis=1).astype(np.float32))
            report=dict(nrmse=float(np.mean(scores)),positions=list(usable[setting]),loopback_lag=lag,method='staged',training=[t['file'] for t in fit],held_out=[t['file'] for t in held],scores=scores)
            report['fit_budget']=fit_budget
            write_json(model_dir/'validation.json',report)
        elif fitted_models is None:
            notify(f'{prefix}: training Capture…')
            report = train(SimpleNamespace(session=session, loopback=None, calibration=cal, setting=setting, out=model_dir,
                                           steps=0 if setting in mute_settings else (140 if len(grid.settings) > 1 else 100), epochs=epochs,
                                           mute=setting in mute_settings, stages=6, lut=256, lr=.0006,
                                           seed_model=None, hold_out=None, device='cpu', balanced=balanced),
                           progress=lambda message: notify(f'{prefix} · {message}'), check=check,
                           on_steps=lambda done,total,epochs,batches: progress('training',done=done,total=total,epochs=epochs,batches=batches))
        else:
            source = fitted_models[setting]
            report = json.loads((source/'validation.json').read_text(encoding='utf-8'))
            if tuple(report['positions']) != usable[setting] or report['loopback_lag'] != cal['lag_samples']:
                raise ValueError(f'Fitted model at setting {setting} does not match the capture or alignment.')
            model_dir.mkdir()
            for name in ('model.sabp', 'validation.json'):
                shutil.copyfile(source/name, model_dir/name)
            if (source/'validation.wav').is_file():
                shutil.copyfile(source/'validation.wav', model_dir/'validation.wav')
            if (source/'dynamic.npz').is_file():
                from .dynamic_fit import load_dynamic
                if len(grid.settings) != 1:
                    raise ValueError('Dynamic clipping requires one measured setting.')
                dynamic = load_dynamic(source/'dynamic.npz')
                shutil.copyfile(source/'dynamic.npz', model_dir/'dynamic.npz')
        reports.append(dict(report, setting=setting))
        models.append(load_bytes((model_dir/'model.sabp').read_bytes()))
    grid.write_header(out/'SAB_generated_profile.h', models, dynamic)
    c_source, h_source = export_capture_sources(out)
    scores = [r['nrmse'] for r in reports if r['nrmse'] is not None]
    error = (sum(s*s for s in scores)/max(1, len(scores)))**.5
    check()
    on_progress(phase='linking')
    notify(f'Sources saved in {out}. Building SAB DSP firmware…')
    image_path = link_capture(out, check)
    method = ('Imported dynamic' if dynamic is not None else 'Imported fit' if fitted_models is not None
              else 'Staged' if staged and len(grid.settings)==1 else 'Balanced' if balanced else 'Original')
    write_build(out, manifest, dict(effect='Capture', method=method, settings=grid.settings, image=image_path.name,
                                      sources=[c_source.name, h_source.name, 'SAB_generated_profile.h'],
                                      bytes=image_path.stat().st_size, flash_base='0x08020000', flashed=False,
                                      simulated=manifest['simulated'], nrmse=error, reports=reports,
                                      loopback=dict(lag_samples=cal['lag_samples'], sample_rate=cal['sample_rate'],
                                                    source=cal.get('source', str(loopback) if loopback else 'session calibration')),
                                      controls=[dict(knob=names[k], label=label, positions=axis)
                                                for (k,label,_),axis in zip(grid.controls,grid.axes)],
                                      mute_settings=list(mute_settings), unusable_positions=grid.missing,
                                      substituted_grid_corners=grid.filled_cells))
    return image_path, error, len(grid.settings), len(grid.missing)


def link_capture(out, check, model_symbol='sab_profile_models'):
    """Compile an isolated generated Capture implementation; never flash it."""
    c_source, h_source = out/'SAB_capture.c', out/'SAB_capture.h'
    try:
        make, nm, env = build_environment(APP/'Debug')
    except (OSError, ValueError, RuntimeError) as exc:
        raise RuntimeError(f'{exc} Capture sources were saved in {out}.') from exc
    with tempfile.TemporaryDirectory(prefix='sab-capture-', dir=os.environ.get('TMPDIR') or None) as temp:
        copy = Path(temp)/'app'
        shutil.copytree(APP, copy, ignore=shutil.ignore_patterns('tools', '.settings', '.vscode', '__pycache__',
                                                                '*.o', '*.d', '*.elf', '*.bin', '*.hex', '*.map', '*.su', '*.cyclo', 'sabv3_APP.list'))
        effects = copy/'SAB_effects'
        shutil.copyfile(c_source, effects/'Src'/c_source.name)
        shutil.copyfile(h_source, effects/'Inc'/h_source.name)
        shutil.copyfile(out/'SAB_generated_profile.h', effects/'Inc'/'SAB_generated_profile.h')
        # The generated makefiles contain both make-escaped and quoted native absolute paths.
        debug = copy/'Debug'
        for f in (*debug.rglob('*.mk'), debug/'makefile', debug/'objects.list'):
            text = f.read_bytes()
            for old, new in ((APP.as_posix(), copy.as_posix()), (str(APP), str(copy))):
                text = text.replace(old.encode(), new.encode())
            f.write_bytes(text)
        check()
        log = out/'build.log'
        with log.open('wb') as stream:
            proc = subprocess.Popen([make, '-f', 'makefile', '-j4', 'all'], cwd=debug, env=env,
                                    stdout=stream, stderr=subprocess.STDOUT)
            # Finish the local build even when the caller closes; no device I/O is performed.
            if proc.wait() != 0:
                raise RuntimeError(f'Firmware build failed; Capture sources are saved beside {log}.')
        check()
        image = (debug/'sabv3_APP.bin').read_bytes()
        symbols = subprocess.check_output([str(nm), str(debug/'sabv3_APP.elf')], env=env, text=True)
        sp, reset = struct.unpack_from('<II', image)
        if not (0x24000000 < sp <= 0x24050000 and reset & 1 and 0x08020000 <= reset < 0x08020000 + len(image)
                and len(image) <= 0xc0000 and b'Capture\x00' in image and ' SAB_capture_process_block' in symbols
                and ' '+model_symbol in symbols):
            raise RuntimeError('Built image did not pass the Capture/application link checks.')
        shutil.copyfile(debug/'sabv3_APP.elf', out/'sabv3_APP.elf')
        image_path = out/'sabv3_APP.bin'
        image_path.write_bytes(image)
        if image_path.read_bytes() != image:
            raise RuntimeError('Firmware image copy verification failed.')
    return image_path