import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from profiler.nam_fit import split_takes


class NamTests(unittest.TestCase):
    def test_entire_families_are_separated(self):
        families = ('white', 'pink', 'log', 'amplitude', 'bursts', 'am_noise', 'band_noise', 'multitone')
        rows = [dict(file=f'{i}.wav', excitation=k, setting=1) for i,k in enumerate(families)]
        fit, tune, test = split_takes(dict(takes=rows))
        self.assertEqual({t['excitation'] for t in tune}, {'amplitude'})
        self.assertEqual({t['excitation'] for t in test}, set(families[-4:]))
        self.assertEqual({t['excitation'] for t in fit}, {'white','pink','log'})

    @unittest.skipUnless(importlib.util.find_spec('nam'), 'optional NAM environment')
    def test_upstream_roundtrip(self):
        import torch
        from profiler.nam_fit import new_model, restore_model
        torch.set_num_threads(1)
        m = new_model().eval()
        x = torch.linspace(-.1,.1,3072).unsqueeze(0)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            with torch.no_grad():
                y = m(x)
                m.export(path)
                restored = restore_model(path/'model.nam')
                torch.testing.assert_close(y,restored(x))
            doc = json.loads((path/'model.nam').read_text())
            self.assertEqual((doc['architecture'],doc['sample_rate']),('WaveNet',96000))
