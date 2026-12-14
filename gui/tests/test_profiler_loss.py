import unittest
import torch
from profiler.fixed_model import balanced_loss

class ProfilerLossTests(unittest.TestCase):
    def test_quiet_regions_contribute_without_unbounded_silence_penalty(self):
        y = torch.zeros(1,5760); y[:, :1920] = .25; y[:,1920:3840] = .02
        p=y.clone(); p[:,1920:3840]*=.8
        q=y.clone(); q[:,:1920]*=.8
        a=balanced_loss(p,y,torch.tensor([1e-4]),spectral=False)
        b=balanced_loss(q,y,torch.tensor([1e-4]),spectral=False)
        self.assertGreater(float(a),.25*float(b))
        self.assertLess(float(a),float(b))
        z=torch.full_like(y,1e-4,requires_grad=True)
        c=balanced_loss(z,torch.zeros_like(y),torch.tensor([1e-4]),spectral=True)
        c.backward(); self.assertTrue(torch.isfinite(z.grad).all()); self.assertLess(float(c),1.)
