import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np
from scipy.io import wavfile

from profiler.fixed_model import RATE, train


class EpochTests(unittest.TestCase):
    def test_epoch_budget_runs_full_passes_including_partial_batch(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            takes = []
            t = np.arange(18000)/RATE
            for i in range(8):
                x = (.02*np.sin(2*np.pi*(231+13*i)*t)*(t>=.1))
                pcm = np.stack((x,.8*x),axis=1)
                name = f'{i}.wav'
                wavfile.write(path/name,RATE,np.round(pcm*2**31).astype(np.int32))
                takes.append(dict(file=name,positions_percent=[50],setting=1,excitation='log'))
            (path/'session.json').write_text(json.dumps(dict(pedal='Epoch test',takes=takes,simulated=True)))
            opts = SimpleNamespace(session=path,calibration=dict(valid=True,simulated=True,sample_rate=RATE,lag_samples=0),
                                   setting=1,out=path/'trained',steps=99,epochs=2,stages=2,lut=256,
                                   seed_model=None,hold_out='7.wav',device='cpu',lr=.0006)
            messages = []
            steps = []
            report = train(opts,progress=messages.append,on_steps=lambda *state: steps.append(state))
            self.assertEqual(steps,[(i,4,2,2) for i in range(5)])
            self.assertEqual((report['epochs'],report['training_steps']),(2,4))
            self.assertIn('epoch 1/2 (2/4 steps)',messages[0])
            self.assertIn('epoch 2/2 (4/4 steps)',messages[-1])
            self.assertEqual(json.loads((opts.out/'validation.json').read_text())['epochs'],2)
            self.assertTrue((opts.out/'model.sabp').is_file())

    def test_staged_fit_reports_solver_stages(self):
        from profiler.seed_fit import fit_curve
        t = np.arange(6000)/RATE
        a = .02*np.sin(2*np.pi*440*t)
        b = .04*np.sin(2*np.pi*1000*t)
        stages = []
        fit_curve([(a,.8*a),(b,.8*b)],slice(0,len(t)),budget=1,
                  on_stage=lambda done,total,label: stages.append((done,total,label)))
        self.assertEqual([(done,total) for done,total,_ in stages],[(i,4) for i in range(5)])
