import unittest
import numpy as np
from profiler.auto_drive import choose, circuit
from profiler.curve_fit import learned_model, initial, safe_response
from profiler.feedback3 import host_kernel
from profiler.auto_drive import CASCADE


class AutoTests(unittest.TestCase):
    def test_learned_curves_and_recovery(self):
        model = learned_model(initial())
        self.assertEqual(model['curves'].shape, (10,9))
        self.assertTrue(np.all(model['curves'][:,0]==0))
        with host_kernel(CASCADE,model) as (install,run):
            install(model)
            self.assertTrue(safe_response(run))
            x = np.random.default_rng(42).standard_normal(8193)*.07
            y = run(x)
            self.assertGreater(np.std(y),.001)
            install({'curves':np.zeros_like(model['curves'])})
            self.assertGreater(np.linalg.norm(y-run(x)),.001)
            install(model)
            install({'motion':np.zeros_like(model['motion'])})
            self.assertGreater(np.linalg.norm(y-run(x)),.001)
        self.assertFalse(safe_response(lambda x:np.ones_like(x)))

    def test_select_on_tuning_only(self):
        self.assertEqual(choose([.02,.03],[.35,.04]),'feedback')
        self.assertEqual(choose([.18,.3],[.09,.1]),'cascade')
        self.assertEqual(choose([.07],[float('nan')]),'feedback')
        with self.assertRaises(ValueError):
            choose([],[])

    def test_stable_sections(self):
        model=circuit(np.zeros(7))
        for row in model['sections']:
            self.assertLess(max(abs(np.roots([1,*row[3:]]))),1)
