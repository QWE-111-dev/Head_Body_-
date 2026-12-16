"""Use the full SRP sphere outside the two calibrated local sectors."""
from collections import deque
import numpy as np
from meter_pitch import PROFILES

class Spatial:
    def __init__(self,meter):
        self.meter=meter
        if meter is None:
            from near_pitch import NearPitch
            self.near=NearPitch()
        self.last=None
        self.steep=False
        self.recent=deque(maxlen=5)

    def apply(self,row,a):
        if 'az' not in row:
            if 'held_az' in row and self.last is not None:
                return dict(row,held_el=self.last)
            if self.meter is None:self.near.reset()
            else:self.meter.apply({},None)
            self.last=None
            self.steep=False
            self.recent.clear()
            return row
        raw=row['original_el']
        self.recent.append(raw)
        self.steep=abs(raw)>=(39 if self.steep else 44)
        local=any(lo<=row['az']<=hi for lo,hi,_ in PROFILES.values())
        if self.meter is None:
            near=self.near.apply(row)
            if near is not None:
                self.last=near['el']
                return near
            local=False
        elif local and not self.steep:
            estimate=self.meter.apply(row,a)
            if estimate.get('el') is not None:
                self.last=estimate['el']
                return estimate
        else:
            self.meter.apply({},None)
        self.last=raw
        out=dict(row,el=raw,pitch_held=False,spatial=True,relative_before_spatial=row['el'])
        # A pole has no horizontal bearing. Keep the raw azimuth for diagnostics.
        out['az_undefined']=abs(raw)>=70
        if row.get('weak_peak') or row.get('gap',0)<.012:
            out['spatial_warning']='多个方向评分接近'
        elif len(self.recent)>=3 and np.ptp(self.recent)>22:
            out['spatial_warning']='俯仰变化较快'
        elif 'relative_raw' in row and abs(raw-row['relative_raw'])>25:
            out['spatial_warning']='两种俯仰估计差异较大'
        elif row.get('score',0)<.5:
            out['spatial_warning']='四路信号相关性较弱'
        elif local and not self.steep:
            out['spatial_warning']='超出局部标定范围'
        return out
