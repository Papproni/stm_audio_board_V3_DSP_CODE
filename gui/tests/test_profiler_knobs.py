import unittest
import numpy as np
from profiler.capture_grid import CaptureGrid
from profiler.feedback3 import coefficients, SEED, MASK
from profiler.feedback_knobs import pack, validate_grid


class AdjustableFeedbackTests(unittest.TestCase):
    def test_interpolates_nonuniform_grid_and_omits_locked_controls(self):
        rows = {1:(0,50,0),2:(0,50,100),3:(25,50,0),4:(25,50,100),5:(100,50,0),6:(100,50,100)}
        grid = CaptureGrid(['Gain','Fixed','Tone'],rows,rows.values())
        validate_grid(grid,list(rows.values()))
        self.assertEqual([x[1] for x in grid.controls],['GAIN','TONE'])
        models = []
        for gain,_,tone in rows.values():
            model = coefficients(SEED)
            model['constants'][0] = gain
            model['weights'].flat[MASK] = tone
            models.append(model)
        bank = pack(models)
        self.assertEqual(bank.shape,(6,36))
        midpoint = np.array(grid.weights([50,75])) @ bank
        self.assertAlmostEqual(midpoint[0],50)
        np.testing.assert_allclose(midpoint[-24:],75)
        models[0]['sab_feedback3_lut'][0,1] += 1
        with self.assertRaises(ValueError):
            pack(models)

    def test_no_silent_substitution_for_missing_recordings(self):
        points = [(0,), (50,), (100,)]
        with self.assertRaises(ValueError):
            validate_grid(CaptureGrid(['Gain'],{1:(0,),3:(100,)},points),points)
