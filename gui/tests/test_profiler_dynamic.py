import unittest

import numpy as np

from profiler.dynamic_fit import fit_dynamic, run_dynamic
from profiler.fixed_model import run_numpy


class DynamicClippingTests(unittest.TestCase):
    def test_dynamic_fit_recovers_memory_on_unseen_input(self):
        curve = np.tanh(np.linspace(-1,1,256)*2)
        sos = np.tile([1.,0.,0.,1.,0.,0.], (2,1))
        model = (1.,1.,sos,curve)
        delta = -.9*np.linspace(-1,1,256)
        rate = 96000
        alpha = -np.expm1(-1/(rate*.002))
        t = np.arange(12000)/rate
        inputs = [(.5+.45*np.sin(2*np.pi*hz*t))*np.sin(2*np.pi*733*t) for hz in (37,53,71,87)]
        refs = [run_dynamic(model,x,alpha,delta) for x in inputs]
        training = [(x,y,slice(0,len(x)),1.,i==2) for i,(x,y) in enumerate(zip(inputs[:3],refs[:3]))]
        a, fitted = fit_dynamic(model,training,rate)
        x,y = inputs[-1],refs[-1]
        self.assertLess(np.linalg.norm(run_dynamic(model,x,a,fitted)-y),.25*np.linalg.norm(run_numpy(model,x)-y))
        np.testing.assert_array_equal(run_dynamic(model,x,a,np.zeros_like(fitted)),run_numpy(model,x))
        np.testing.assert_array_equal(run_dynamic(model,np.zeros_like(x),a,fitted),0)

    def test_static_reference_does_not_add_memory(self):
        model = (1.,1.,np.tile([1.,0.,0.,1.,0.,0.],(2,1)),np.linspace(-1,1,256))
        x = np.sin(np.arange(1024)/8)
        y = run_numpy(model,x)
        _, delta = fit_dynamic(model,[(x,y,slice(0,len(x)),1.,v) for v in (False,True)],96000)
        self.assertFalse(delta.any())
