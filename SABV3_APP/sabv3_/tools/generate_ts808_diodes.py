"""Generate the original Shockley-pair table used by TS808 (stdout or --check).

Model parameters are assumptions, not measurements from an original pedal:
Is=2.52nA, n=1.752, Vt=25.85mV. Firmware performs no exp/sinh per sample.
"""
from pathlib import Path
import argparse
import math


def table_text():
    values = [2*2.52e-9*math.sinh((i*0.8/256)/(1.752*0.02585)) for i in range(257)]
    text = ('/* Generated from 2*2.52e-9*sinh(v/(1.752*0.02585)), v=i*0.8/256 V.\n'
            ' * Positive anti-parallel diode current (A), i=0..256. No measured pedal data.\n'
            ' * Regenerate with tools/generate_ts808_diodes.py. */\n'
            'static const float diode_current[257] = {\n')
    for i in range(0, 257, 4):
        text += '    '+', '.join(f'{x:.9e}f' for x in values[i:i+4])+',\n'
    return text+'};\n'


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    text = table_text()
    if args.check:
        path = Path(__file__).resolve().parents[1]/'SAB_effects/Src/SAB_ts808_diodes.inc'
        if path.read_text() != text:
            raise SystemExit('TS808 diode table differs from generator')
        print('PASS: all 257 TS808 diode-current entries match generator')
    else:
        print(text, end='')
