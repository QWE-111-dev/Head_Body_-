import unittest
import json,struct,zlib
import numpy as np
from scipy.signal import butter,sosfilt
from srp import SRP
import field,stream
from live_engine import Engine

class TestLive(unittest.TestCase):
    def test_near_front(self):
        from near_pitch import FRONT_DELAY,FRONT_SRP,LIMIT
        from live_panel import display_pitch
        e=Engine(near=True)
        for i,az in enumerate([359.,0.,5.]):
            r=dict(az=az,original_el=FRONT_SRP[i],el=4.,vertical_samples=FRONT_DELAY[i],
                   score=.8,closure_error=.1)
            out=e.meter.apply(r,None)
            self.assertEqual(out['az'],az)
            self.assertAlmostEqual(out['el'],(i-1)*LIMIT)
            self.assertIsNone(display_pitch(out)[1])
        held=e.meter.apply(dict(held_az=5.,held_el=1.),None)
        self.assertAlmostEqual(held['held_el'],LIMIT)
        self.assertIn('local_warning',e.meter.apply(dict(r,closure_error=.8),None))
        self.assertTrue(e.meter.apply(dict(r,original_el=84.),None)['spatial'])
        self.assertTrue(e.meter.apply(dict(r,az=200.),None)['spatial'])
        self.assertTrue(e.meter.apply(dict(r,az=270.,original_el=-16.),None)['local_left'])
        self.assertNotIn('el',e.meter.apply(dict(status='quiet'),None))

    def test_full_poles(self):
        e=Engine(full=True)
        self.assertEqual(sum(abs(e.solver.dirs[:,2])==1.),2)
        self.assertFalse(any(abs(Engine().solver.dirs[:,2])==1.))
        for sign in (1,-1):
            row=dict(az=250.,original_el=90.*sign,el=None,gap=.1,score=.8)
            out=e.meter.apply(row,None)
            self.assertEqual(out['el'],90.*sign)
            self.assertTrue(out['az_undefined'])
            self.assertEqual(e.meter.apply(dict(held_az=250,held_el=None),None)['held_el'],90.*sign)
            e.meter.apply(dict(status='quiet'),None)
            self.assertIsNone(e.meter.last)
        row=dict(az=90.,original_el=21.,el=2.,gap=.1,score=.8)
        self.assertNotIn('spatial_warning',e.meter.apply(row,None))
        self.assertIn('spatial_warning',e.meter.apply(dict(row,weak_peak=True),None))

    def test_pole_signals(self):
        cfg=json.loads(field.PROFILE.read_text())
        solver=SRP(cfg,full=True)
        noise=sosfilt(butter(4,4100,fs=24000,output='sos'),np.random.default_rng(34).normal(size=13000))*500
        for sign in (-1,1):
            tau=np.r_[0,(np.array(cfg['bias'])-np.array(cfg['response'])@[0,0,sign])[:3]]
            x=np.column_stack([np.interp(np.arange(400,12400)-t,np.arange(len(noise)),noise) for t in tau])
            self.assertEqual(solver.analyze(x,smooth=False)['el'],90.*sign)

    def test_meter_calibration(self):
        from unittest.mock import patch
        from meter_pitch import MeterPitch,PROFILES,ANGLE
        for sector,az in [('left',250),('rear',200)]:
            for i,raw in enumerate(PROFILES[sector][2]):
                m=MeterPitch()
                with patch('meter_pitch.signature',return_value=m.refs[sector][i]):
                    out=m.apply(dict(az=az,original_el=raw,el=None),None)
                self.assertAlmostEqual(out['el'],(i-1)*ANGLE)
                self.assertEqual(out['az'],az)
                self.assertEqual(m.apply(dict(held_az=az,held_el=None),None)['held_el'],out['el'])
                self.assertNotIn('el',m.apply(dict(status='quiet'),None))
                self.assertIsNone(m.last)
        self.assertEqual(m.apply(dict(az=90,el=12),None)['el'],12)
        e=Engine(meter=True,local_left=True,lower_reference=True)
        self.assertIsNone(e.matcher)
        self.assertFalse(e.local_left)
        self.assertTrue(e.solver.consensus)
        self.assertFalse(Engine().solver.consensus)

    def test_meter_distance(self):
        from meter_pitch import MeterPitch,path_distance
        refs=MeterPitch().refs['left']
        mid=(refs[0]+refs[1])/2
        self.assertLess(path_distance(mid,refs),1e-10)
        self.assertGreater(path_distance(2*refs[0]-refs[1],refs),.1)

    def test_meter_delay_guard(self):
        from meter_pitch import MeterPitch
        from unittest.mock import patch
        m=MeterPitch()
        row=dict(az=250.,el=None,original_el=-14.,vertical_samples=1.0,closure_error=.4)
        with patch('meter_pitch.signature',return_value=m.refs['left'][1]):
            for _ in range(3):self.assertNotIn('meter_delay_el',m.apply(row,None))
            self.assertGreater(m.apply(row,None)['meter_delay_el'],0)
            for _ in range(2):out=m.apply(dict(row,closure_error=.9),None)
            self.assertNotIn('meter_delay_el',out)
            m.apply(dict(status='quiet'),None)
            self.assertFalse(m.lags)

    def test_three_heights(self):
        from pitch import left_at_30cm
        for raw,rel,target in [(-35.091,-11.379,-33.69),(-15.993,7.182,0),(39.094,43.929,33.69)]:
            row=dict(az=250.,original_el=raw,el=rel)
            result=left_at_30cm(row)
            self.assertAlmostEqual(result['el'],target,places=2)
            self.assertEqual(result['az'],250.)
            self.assertNotIn('local_warning',result)
            self.assertEqual(left_at_30cm(dict(row,az=90.))['el'],rel)
        self.assertIn('local_warning',left_at_30cm(dict(row,el=-10)))
        self.assertFalse(Engine(relative=True).local_left)
        self.assertIsNone(Engine(relative=True,local_left=True,lower_reference=True).matcher)

    def test_left_pitch_display(self):
        from live_panel import display_pitch
        row=dict(az=254.34,el=3.28,original_el=-21.03)
        self.assertEqual(display_pitch(row)[0],3.28)
        self.assertTrue(display_pitch(row)[1])
        self.assertEqual(row['el'],3.28)
        self.assertEqual(display_pitch(dict(held_az=254,held_el=3,original_el=-21)),(3,None))
        self.assertEqual(display_pitch(dict(az=254,el=None,pitch_warning='无信号')),(None,'无信号'))
        self.assertEqual(display_pitch(dict(row,az=90))[0],3.28)
        self.assertEqual(display_pitch(dict(row,el=-22))[0],-22)
        self.assertEqual(display_pitch(dict(az=254,el=3))[0],3)

    def test_optional_reference(self):
        from unittest.mock import patch
        import left_reference as ref
        self.assertIsNone(Engine(relative=True).matcher)
        self.assertIsNone(Engine(classic=True,relative=True,lower_reference=True).matcher)
        if not ref.FILE.exists():self.skipTest('Local reference unavailable')
        m=Engine(relative=True,lower_reference=True).matcher
        left=dict(az=270.,el=4.)
        with patch.object(ref,'signature',return_value=m.refs[1]):
            self.assertEqual(m.apply(left,None)['el'],4.)
            self.assertEqual(m.apply(dict(az=90.,el=7.),None)['el'],7.)
            self.assertEqual(m.apply(left,None)['el'],4.)
            r=m.apply(left,None)
            self.assertTrue(r['left_below_candidate'])
            self.assertEqual(r['tentative_el'],4.)
            self.assertIsNone(r['el'])
            self.assertEqual(r['az'],270.)
        with patch.object(ref,'signature',return_value=m.refs[0]):
            self.assertEqual(m.apply(left,None)['el'],4.)

    def test_relative_pitch(self):
        from pitch import estimate,W,M,Pitch
        from direction import S
        for deg in [-45,0,30,60]:
            x,y=.4,-1.
            z=W@[x,y,1]-50*S*np.sin(np.radians(deg))
            self.assertAlmostEqual(estimate(M@[x,y,z]),deg)
        with self.assertRaises(ValueError):estimate(M@[0,0,12])
        out=Pitch().apply({'az':191.9,'el':-32},np.zeros((12000,4)))
        self.assertEqual(out['az'],191.9)
        self.assertIsNone(out['el'])

    def test_left_reference(self):
        from live_engine import trim_left
        self.assertEqual(trim_left({'az':270,'el':-16})['el'],0)
        self.assertEqual(trim_left({'held_az':270,'held_el':-6})['held_el'],10)
        for az,el in [(0,10),(90,-15),(180,3),(270,75),(315,-16)]:
            row=trim_left(dict(az=az,el=el))
            self.assertEqual((row['az'],row['el']),(az,el))
        self.assertNotIn('el',trim_left(dict(status='quiet')))
        for a in range(-85,85):
            self.assertLess(trim_left(dict(az=270,el=a))['el'],trim_left(dict(az=270,el=a+1))['el'])

    def test_tracking_gaps(self):
        solver=SRP()
        solver.noise=np.full(4,-60.)
        solver.previous=np.array([0.,1.,0.])
        weak=np.random.default_rng(88).normal(size=(12000,4))
        for i in range(4):
            row=solver.analyze(weak,5)
            self.assertNotIn('az',row)
            self.assertIn('held_az',row)
        self.assertNotIn('held_az',solver.analyze(weak,5))
        solver.previous=np.array([0.,1.,0.])
        weak[:,3]=0
        self.assertNotIn('held_az',solver.analyze(weak,5))
        self.assertIsNone(solver.previous)

    def test_timestamps(self):
        e=Engine()
        t=[]
        e.stamp(t,1,[0xffffffff-100],1600000,32000)
        e.stamp(t,2,[1599899],1600000,32000)
        self.assertEqual(t,[0,1600000])
        with self.assertRaises(ValueError):e.stamp(t,3,[6000000],1600000,32000)
        with self.assertRaises(ValueError):e.stamp(t,12,[0]*8,1600000,32000)

    def test_packet(self):
        data=bytearray(stream.SIZE)
        data[:4]=stream.MAGIC
        def crc():struct.pack_into('<I',data,len(data)-4,zlib.crc32(data[:-4]))
        crc()
        stream.parse(data,0)
        with self.assertRaises(ValueError):stream.parse(data,1)
        data[124]^=1
        with self.assertRaises(ValueError):stream.parse(data,0)
        data[8]=7
        crc()
        with self.assertRaises(ValueError):stream.parse(data,0)

    def test_field(self):
        cfg=json.loads(field.PROFILE.read_text())
        noise=sosfilt(butter(4,4100,fs=24000,output='sos'),np.random.default_rng(51).normal(size=13000))*500
        for classic in [False,True]:
            solver=SRP(cfg,classic)
            for az,el in [(0,0),(90,0),(270,-20),(330,60)]:
                a,b=np.radians([az,el])
                v=[np.sin(a)*np.cos(b),np.cos(a)*np.cos(b),np.sin(b)]
                tau=np.r_[0,(np.array(cfg['bias'])-np.array(cfg['response'])@v)[:3]]
                x=np.column_stack([np.interp(np.arange(400,12400)-t,np.arange(len(noise)),noise) for t in tau])
                row=solver.analyze(x,smooth=False)
                self.assertLess(abs((row['az']-az+180)%360-180),6)
                self.assertLess(abs(row['el']-el),6)
                self.assertNotIn('az',solver.analyze(np.zeros_like(x)))
                solver.noise=np.zeros(4)
                self.assertNotIn('az',solver.analyze(x))
                solver.noise=None

if __name__=='__main__':unittest.main()
