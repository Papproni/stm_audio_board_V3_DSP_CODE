import os
from pathlib import Path
import unittest
import numpy as np
from profiler.feedback3 import split, DELAY, coefficients, host_kernel, SEED, MASK


class FeedbackTests(unittest.TestCase):
    @unittest.skipUnless(any((Path(os.environ.get('ProgramFiles','C:/Program Files'))/'Microsoft Visual Studio').glob('*/*/VC/Auxiliary/Build/vcvars64.bat')), 'MSVC not installed')
    def test_float_kernel_and_sparse_correction(self):
        model = coefficients(SEED)
        x = np.zeros(4096, dtype='f')
        x[100] = .05
        features = np.empty((len(x),14),'f')
        with host_kernel() as (install,run):
            install(model)
            y = run(x,features)
            np.testing.assert_array_equal(features[:,13],y)
            self.assertGreater(np.linalg.norm(y),0)
            self.assertEqual(len(set(MASK)),24)
            model['weights'].flat[MASK] = .01
            install(model)
            self.assertGreater(np.linalg.norm(run(x)-y),0)
            np.testing.assert_array_equal(run(x*0),x*0)

    def test_quality_and_split(self):
        rows = [dict(file=k+'.wav', excitation=k, setting=1) for k in
                ('log','white','pink','amplitude','multitone','band_noise','am_noise','bursts','guitar')]
        rows.append(dict(rows[0],file='bad.wav',near_clipping=True))
        train, tune, test = split(rows)
        self.assertEqual([r['excitation'] for r in train], ['log','white','pink'])
        self.assertEqual([r['excitation'] for r in tune], ['amplitude'])
        self.assertEqual(len(test),5)
        self.assertEqual(DELAY,20)
        with self.assertRaises(ValueError):
            split(rows[:4])
        with self.assertRaises(ValueError):
            split(rows + [dict(rows[0],file='guitar.wav')])
