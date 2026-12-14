import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer
from web import server


class ProfilerWebTests(unittest.TestCase):
    def test_dense_capture_plan_respects_total_take_limit(self):
        async def run(root):
            with patch.dict(server.CFG, profiler_output=root):
                async with TestClient(TestServer(server.build_app())) as client:
                    config={'mode':'fixed','simulated':True,'levels':[-24],'band':[20,20000],
                            'detail':{'name':'Custom','steps_per_octave':1000,'seconds':.1}}
                    response=await client.post('/api/profiler/session',json=config)
                    self.assertEqual(response.status,200)
                    job=await response.json()
                    self.assertEqual(len(job['matrix']['points']),9967)
                    self.assertEqual(job['progress']['total'],9985)
                    response=await client.post('/api/profiler/session',json=dict(config,levels=[-24,-12]))
                    self.assertEqual(response.status,400)
                    self.assertIn('12,000 take limit',await response.text())
        with tempfile.TemporaryDirectory() as d:
            asyncio.run(run(Path(d)))

    def test_matrix_records_progress_and_restores_saved_dots(self):
        async def run(root):
            with patch.dict(server.CFG, profiler_output=root):
                async with TestClient(TestServer(server.build_app())) as client:
                    config={'mode':'fixed','simulated':True,'levels':[-24],'band':[100,200],
                            'detail':{'name':'Custom','steps_per_octave':1,'seconds':.1}}
                    j=await (await client.post('/api/profiler/session',json=config)).json()
                    self.assertEqual(j['matrix']['points'],[[9,-24,100],[10,-24,200]])
                    self.assertEqual(j['matrix']['states'],['pending','pending'])
                    self.assertEqual(j['progress']['remaining'],12)
                    self.assertIsNone(j['progress']['remaining_seconds'])
                    url='/api/profiler/'+j['id']
                    self.assertEqual((await client.post(url+'/record',json={'confirmed':True})).status,200)
                    for _ in range(240):
                        j=await (await client.get(url)).json()
                        if not j['busy']: break
                        await asyncio.sleep(.025)
                    self.assertEqual(j['status'],'complete',j)
                    self.assertEqual(j['matrix']['states'],['saved','saved'])
                    self.assertEqual(j['progress']['remaining'],0)
                    self.assertTrue(j['progress']['finished_at'])
                async with TestClient(TestServer(server.build_app())) as client:
                    restored=await (await client.post('/api/profiler/session',json={'resume':j['id']})).json()
                    self.assertEqual(restored['matrix'],j['matrix'])
                    self.assertEqual(restored['progress']['remaining'],0)
        with tempfile.TemporaryDirectory() as d:
            asyncio.run(run(Path(d)))

    def test_demo_loopback_reports_three_exact_repeats(self):
        async def run(root):
            with patch.dict(server.CFG, profiler_output=root):
                async with TestClient(TestServer(server.build_app())) as client:
                    config={'mode':'loopback','bode':{'mode':'hz','step':5},'band':[100,5000]}
                    j=await (await client.post('/api/profiler/session',json=config)).json()
                    url='/api/profiler/'+j['id']
                    self.assertEqual((await client.post(url+'/record',json={'confirmed':True})).status,200)
                    for _ in range(120):
                        j=await (await client.get(url)).json()
                        if not j['busy']: break
                        await asyncio.sleep(.025)
                    self.assertEqual(j['status'],'complete',j)
                    self.assertEqual(j['takes'],6)
                    self.assertTrue(j['calibration']['repeatability_measured'])
                    response=await (await client.get('/api/profiler/loopback/'+j['id'])).json()
                    self.assertEqual(response['bode'],dict(mode='hz',step=5,frequency_hz=[100,5000]))
                    f=response['takes'][0]['response']['frequency_hz']
                    self.assertGreater(len(f),80)
                    self.assertEqual(f,sorted(set(f)))
                    self.assertTrue(all(100<=v<=5000 for v in f))
                    self.assertEqual(list(j['calibration']['repeat_nrmse_by_level'].values()),[0,0,0])
        with tempfile.TemporaryDirectory() as d:
            asyncio.run(run(Path(d)))

    def test_demo_records_and_downloads_pcm24_without_serial(self):
        async def run(root):
            with patch.dict(server.CFG, profiler_output=root):
                async with TestClient(TestServer(server.build_app())) as client:
                    page = await client.get('/profiler')
                    self.assertEqual(page.status, 200)
                    r = await client.post('/api/profiler/session', json={'mode':'one','knobs':['Gain','Tone'],'fixed':[50,55], 'swept':0, 'grid':[0,100], 'levels':[-24], 'simulated':True})
                    self.assertEqual(r.status, 200, await r.text()); j=await r.json()
                    self.assertEqual(j['point'], [0,55]); self.assertEqual(j['settings'],2)
                    url='/api/profiler/'+j['id']
                    r=await client.post(url+'/record',json={'confirmed':True}); self.assertEqual(r.status,200,await r.text())
                    for _ in range(200):
                        j=await (await client.get(url)).json()
                        if not j['busy']: break
                        await asyncio.sleep(.025)
                    self.assertEqual(j['status'],'ready',j)
                    self.assertEqual(j['point'],[100,55]); self.assertEqual(j['takes'],8)
                    wav=await client.get(url+'/take/0001-01.wav'); self.assertEqual(wav.status,200)
                    self.assertEqual((await wav.read())[:4],b'RIFF')
        with tempfile.TemporaryDirectory() as d:
            asyncio.run(run(Path(d)))
