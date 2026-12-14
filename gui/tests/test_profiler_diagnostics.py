import unittest
import numpy as np

from profiler.diagnostics import detail_config, diagnostic_jobs, diagnostic_score, diagnostic_stimulus
from profiler.measurement import unpack


class DiagnosticsTests(unittest.TestCase):
    def test_custom_octave_density_limit(self):
        cfg={'name':'Custom','steps_per_octave':1000,'seconds':.1}
        jobs=diagnostic_jobs(detail_config(cfg),[20,20000],[-24])
        frequencies=[row['frequency_hz'] for kind,_,row in jobs if kind=='stepped']
        self.assertEqual(len(frequencies),9967)
        self.assertEqual((frequencies[0],frequencies[-1]),(20,20000))
        self.assertEqual(frequencies,sorted(set(frequencies)))
        with self.assertRaisesRegex(ValueError,'1–1,000 steps'):
            detail_config(dict(cfg,steps_per_octave=1001))

    def test_octave_grid_reuses_drive_levels_and_keeps_endpoints(self):
        cfg=detail_config({'name':'Custom','steps_per_octave':2,'seconds':.25})
        levels=[-24,-18,-12]
        jobs=[(db,extra['frequency_hz']) for kind,db,extra in diagnostic_jobs(cfg,[100,410],levels) if kind=='stepped']
        expected=[100,100*2**.5,200,200*2**.5,400,410]
        self.assertEqual(len(jobs),18)
        for db in levels:
            np.testing.assert_allclose([f for db2,f in jobs if db2==db],expected)
        exact=[extra['frequency_hz'] for kind,_,extra in diagnostic_jobs(cfg,[100,400],[-24]) if kind=='stepped']
        np.testing.assert_allclose(exact,expected[:-1])

    def test_quick_matrix_counts_points(self):
        jobs=list(diagnostic_jobs(detail_config({'name':'Quick'}),[20,20000],[-36,-24,-12]))
        self.assertEqual(sum(k=='stepped' for k,_,_ in jobs),72)
        self.assertTrue(any(k=='decay' for k,_,_ in jobs))

    def test_stepped_measurement_reports_known_gain_and_fixed_latency(self):
        x,m=diagnostic_stimulus('stepped',96000,64,-24,dict(frequency_hz=463.1,seconds=.25))
        q=np.round(.5*np.pad(unpack(x),(232,0))[:-232]*8388608).astype(np.int32)
        y=np.column_stack((q,q>>8,q>>16)).astype(np.uint8).tobytes()
        d=diagnostic_score(x,y,96000,m,{'lag_samples':232,'valid':True})
        self.assertAlmostEqual(d['gain_db'],-6.0206,places=3)
        self.assertAlmostEqual(d['phase_degrees'],0,places=2)
        self.assertLess(d['thd'],.0001)
