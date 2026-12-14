import tempfile
import unittest
from pathlib import Path
from profiler.results import write_build, tracking


class ResultTests(unittest.TestCase):
    def test_scored_takes_and_tuning_are_separate(self):
        manifest = dict(pedal='Drive',mode='fixed',knobs=['Gain'],takes=[
            dict(file='a.wav',excitation='bursts',drive_dbfs=-12)])
        report = dict(setting=1,positions=[50],nrmse=.02,held_out=['a.wav','b.wav'],
                      scores=[.01,.03],tuning=['c.wav'],selection=dict(winner='feedback',feedback=[.005]))
        data = dict(method='Feedback',reports=[report],nrmse=.02)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            write_build(out,manifest,data)
            text = (out/'result.txt').read_text(encoding='utf-8')
            for field in ('Feedback','Gain 50%','bursts','-12','a.wav','b.wav','3.00%','1/2','0.50%'):
                self.assertIn(field,text)
            self.assertTrue((out/'build.json').is_file())

    def test_legacy_and_missing_scores_keep_file_order(self):
        reports = [dict(held_out='a.wav',nrmse=.04),dict(held_out=['b.wav','c.wav'],scores=[None,.01])]
        tables = tracking({},dict(reports=reports),'build')['tables']
        rows = next(t['rows'] for t in tables if t['title']=='Validation takes')
        self.assertEqual(len(rows),3)
        self.assertIn('4.00%',rows[0]); self.assertIn('b.wav',rows[1]); self.assertIn('1.00%',rows[2])
        self.assertNotIn('1.00%',rows[1])
