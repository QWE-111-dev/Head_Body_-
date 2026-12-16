import unittest
import numpy as np
from scipy import signal
import direction as d

class Test(unittest.TestCase):
    def test_angles(self):
        xyz=np.vstack([d.HEAD,[3,18,50]])
        rng=np.random.default_rng(19)
        noise=signal.sosfilt(signal.butter(5,3800,fs=24000,output='sos'),rng.normal(size=11000))*150
        cal=np.array([0,0,29,0,29,29])
        for az,el in [(0,0),(90,30),(225,-40),(315,10)]:
            a,b=np.radians([az,el])
            v=[np.sin(a)*np.cos(b),np.cos(a)*np.cos(b),np.sin(b)]
            lags=-xyz@v*d.S+[0,0,0,29]
            y=np.column_stack([np.interp(np.arange(200,10440)-t,np.arange(len(noise)),noise) for t in lags])
            u,w=d.locate(d.delays(y),xyz,cal)
            self.assertLess(abs((u-az+180)%360-180),2)
            self.assertLess(abs(el-w),2)

    def test_silence(self):
        with self.assertRaises(ValueError):d.delays(np.zeros((10240,4)))

if __name__=='__main__': unittest.main()
