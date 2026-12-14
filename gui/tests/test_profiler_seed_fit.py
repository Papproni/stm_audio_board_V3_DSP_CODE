import unittest
import numpy as np
from scipy import signal
from profiler.seed_fit import fit_curve, calculate

class SeedFitTests(unittest.TestCase):
    def test_seed_learns_gain_without_changing_sample_scale(self):
        x=np.random.default_rng(59).normal(0,.01,20000)
        z=signal.sosfilt(signal.butter(1,500,btype='high',fs=96000,output='sos'),x)
        y=.12*np.tanh(50*z)
        c=fit_curve([(x,y)],slice(2000,18000),budget=65)
        self.assertLess(np.linalg.norm((calculate(c,x)-y)[2000:18000])/np.linalg.norm(y[2000:18000]),.22)
