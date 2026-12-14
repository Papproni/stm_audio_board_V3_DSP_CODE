"""One presentation for the HTML tracking view and portable result.txt."""
from collections import defaultdict
from math import isfinite
from statistics import mean
from .measurement import write_json


def valid(v):
    return isinstance(v,(int,float)) and isfinite(v)


def pct(v):
    return f'{100*v:.2f}%' if valid(v) else '—'


def tracking(manifest,build,name):
    reports = build.get('reports',[])
    files = {t['file']:t for t in manifest.get('takes',[])}
    knobs = manifest.get('knobs',[])
    methods = list(dict.fromkeys(r['method'] for r in reports if r.get('method')))
    method = build.get('method') or ', '.join(methods) or 'Not recorded (legacy build)'
    loop = build.get('loopback') or {}
    settings,details,tuning,training = [],[],[],[]
    groups = defaultdict(list)
    scores = []
    def describe(file):
        t = files.get(file,{})
        level = t.get('drive_dbfs')
        freq = t.get('frequency_hz')
        return [t.get('excitation','—'),f'{level:.2f}' if valid(level) else '—',
                f'{freq:.2f}' if valid(freq) else '—',file]
    for index,r in enumerate(reports,1):
        setting = str(r.get('setting',index))
        positions = ', '.join(f'{knobs[i] if i<len(knobs) else i+1} {v}%' for i,v in enumerate(r.get('positions') or []))
        held = r.get('held_out') or []
        held = [held] if isinstance(held,str) else held
        values = r.get('scores') or ([r.get('nrmse')] if len(held)==1 else [])
        good = [v for v in values if valid(v)]
        scores.extend(good)
        selection = r.get('selection') or {}
        settings.append([setting,positions or '—',r.get('method') or method,pct(r.get('nrmse')),
                         str(len(good)),pct(min(good,default=None)),pct(max(good,default=None)),
                         str(len(r['training'])) if isinstance(r.get('training'),list) else '—',
                         str(len(r.get('tuning') or [])),str(r.get('delay_samples','—'))])
        for i in range(max(len(held),len(values))):
            info = describe(held[i] if i<len(held) else '—')
            v = values[i] if i<len(values) else None
            details.append([setting,*info,pct(v),'—' if not valid(v) else 'Yes' if v<=.01 else 'No'])
            if valid(v):
                groups['Signal',info[0]].append(v)
                groups['Drive (dBFS)',info[1]].append(v)
        for key,label in [('feedback','Feedback'),('cascade','Cascade'),('curves','Learned curves')]:
            candidate = selection.get(key) or []
            for i,v in enumerate(candidate):
                names = r.get('tuning') or []
                tuning.append([setting,label,*describe(names[i] if i<len(names) else '—'),pct(v)])
        if r.get('training_steps') is not None or r.get('seed'):
            training.append([setting,str(r.get('seed','—')),str(r.get('training_steps','—')),
                             str(r.get('epochs') or '—'),r.get('validation','—')])
    winners = sorted({r['selection']['winner'] for r in reports if (r.get('selection') or {}).get('winner')})
    lines = [f"{manifest.get('pedal','Capture')} · {name}",
             'Fit: '+('Auto drive → ' if winners else '')+method,
             f"Mode: {manifest.get('mode','—')} · {'Simulation' if build.get('simulated') else 'Recorded session'} · {len(files)} recordings",
             f"Waveform error (NRMSE): {pct(build.get('nrmse')) if any(valid(r.get('nrmse')) for r in reports) else 'Not scored'}"+(' · RMS across settings' if len(reports)>1 else ''),
             f"1% target: {sum(v<=.01 for v in scores)}/{len(scores)} scored takes · Best: {pct(min(scores,default=None))} · Worst: {pct(max(scores,default=None))}" if scores else 'No per-take scores saved.',
             f"Sample rate: {loop.get('sample_rate',manifest.get('sample_rate','—'))} Hz · Loopback: {loop.get('lag_samples','—')} samples",
             f"Firmware: {build.get('image','—')} · {build.get('bytes','—')} bytes"]
    if build.get('post_eq'):
        lines.append('Post EQ: '+build['post_eq'])
    if build.get('unusable_positions'):
        lines.append('Unusable positions: '+str(build['unusable_positions']))
    if build.get('mute_settings'):
        lines.append('Muted settings: '+str(build['mute_settings']))
    tables = []
    def add(title,columns,rows):
        if rows:
            tables.append(dict(title=title,columns=columns.split('|'),rows=rows))
    add('Settings','Setting|Knobs|Fit|Error|Scored|Best|Worst|Training|Tuning|Delay (samples)',settings)
    add('By signal and input level','Group|Value|Takes|Mean error|Best|Worst|At or below 1%',
        [[kind,label,str(len(v)),pct(mean(v)),pct(min(v)),pct(max(v)),str(sum(e<=.01 for e in v))]
         for (kind,label),v in sorted(groups.items())])
    add('Validation takes','Setting|Signal|dBFS|Hz|File|Error|≤1%',details)
    add('Fit details','Setting|Starting model|Steps|Epochs|Validation',training)
    add('Tuning only — excluded from validation','Setting|Candidate|Signal|dBFS|Hz|File|Error',tuning)
    return dict(lines=lines,tables=tables)


def text_report(view):
    lines = ['SABv3 Capture result',*view['lines'],'PC validation against saved data, not a test of flashed hardware. Lower error is better.']
    for table in view['tables']:
        rows = [table['columns'],*table['rows']]
        widths = [max(map(len,col)) for col in zip(*rows)]
        lines.extend(['',table['title']])
        for row in rows:
            lines.append('  '.join(v.ljust(w) for v,w in zip(row,widths)).rstrip())
    return '\n'.join(lines)+'\n'


def write_build(out,manifest,data):
    data['post_eq'] = 'Bass 120 Hz, Mid 800 Hz, Treble 6.5 kHz, Presence 3.2 kHz · ±12 dB · flat at 50%'
    # Publish build.json last: its presence tells the GUI the build is complete.
    (out/'result.txt').write_text(text_report(tracking(manifest,data,out.name)),encoding='utf-8')
    write_json(out/'build.json',data)
