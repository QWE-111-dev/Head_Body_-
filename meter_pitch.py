"""One-metre calibration for fixed placements, using the joint four-channel SRP peak."""
from collections import deque
import math
import numpy as np
from pathlib import Path
from left_reference import signature

# Medians from first 42 post-background windows. Lower, level, upper.
PROFILES={
    'left': (230,290,(-19.9101,-14.0704,.6641)),
    'rear': (150,225,(-29.236,-23.35,-12.952)),
}
ANGLE=math.degrees(math.atan2(40,100))
# Median projected vertical delays in samples from the same calibration windows.
DELAYS={'left':(.440,.891,1.206),'rear':(.468,.826,1.333)}

def path_distance(z,refs):
    # Compare to interpolated responses, so intermediate heights are admissible.
    step=refs[1:]-refs[:-1]
    diff=z-refs[:-1]
    along=np.real(diff*step.conj()).sum((1,2))/np.maximum((abs(step)**2).sum((1,2)),1e-12)
    residual=diff-np.clip(along,0,1)[:,None,None]*step
    return float(np.sqrt(np.min(np.mean(abs(residual)**2,axis=(1,2)))))

class MeterPitch:
    def __init__(self):
        with np.load(Path(__file__).with_name('meter_profiles.npz'),allow_pickle=False) as f:
            self.refs=dict(zip(PROFILES,f['refs']))
        self.weights={}
        for name,refs in self.refs.items():
            features=(refs-refs[1]).reshape(3,-1)
            self.weights[name]=np.linalg.pinv(np.c_[features.real,features.imag])@[-ANGLE,0,ANGLE]
        self.history=deque(maxlen=5)
        self.lags=deque(maxlen=11)
        self.sector=None
        self.last=None

    def apply(self,row,a):
        if 'az' not in row:
            if 'held_az' in row and self.last is not None:
                return dict(row,held_el=self.last,meter_sector=self.sector)
            self.history.clear()
            self.lags.clear()
            self.last=self.sector=None
            return row
        sector=next((name for name,(lo,hi,_) in PROFILES.items() if lo<=row['az']<=hi),None)
        if self.sector!=sector:
            self.history.clear()
            self.lags.clear()
            self.last=None
            self.sector=sector
        if sector is None:
            return dict(row,meter_warning='超出一米标定方位，显示四向相对估计')
        raw=row['original_el']
        x=raw
        low,zero,high=PROFILES[sector][2]
        srp=ANGLE*(x-zero)/((high-zero) if x>=zero else (zero-low))
        refs=self.refs[sector]
        z=signature(a)
        distance=path_distance(z,refs)
        delta=(z-refs[1]).ravel()
        spectral=float(np.r_[delta.real,delta.imag]@self.weights[sector])
        # Do not blend an unfamiliar acoustic response into the SRP estimate.
        matched=distance<=.22
        # Bound the influence of a transient jump to a reflection.
        self.history.append(spectral+.25*np.clip(srp-spectral,-10,10) if matched else srp)
        estimate=float(np.median(self.history))
        out=dict(row,meter_sector=sector,relative_before_meter=row['el'],pitch_held=False,
                 meter_raw=x,meter_distance=distance,meter_spectral=spectral,meter_srp=srp)
        # Use projected delays only as a robust multi-window statistic.
        # The original per-window consistency check remains in Pitch.
        if self.lags and abs(raw-self.history_raw)>12:self.lags.clear()
        self.history_raw=raw
        self.lags.append(row.get('vertical_samples') if row.get('closure_error',1)<.65 else None)
        valid=[v for v in self.lags if v is not None]
        if len(valid)>=4 and any(v is not None for v in list(self.lags)[-2:]):
            median=float(np.median(valid))
            mad=float(np.median(np.abs(np.asarray(valid)-median)))
            lo,mid,hi=DELAYS[sector]
            delay_el=ANGLE*(median-mid)/((hi-mid) if median>=mid else (mid-lo))
            if mad<.13 and abs(delay_el)<ANGLE+10:
                out['meter_delay_el']=delay_el
                # Reduce reliance on room-specific spectra as their match worsens.
                # Rear delay estimates overlap near the lower anchor. Use them
                # as a consistency check only, not as an angular correction.
                weight=float(np.clip((distance-.12)/.06,0,1)) if sector=='left' else 0.
                if abs(estimate-delay_el)>12:
                    out['meter_warning']='时延与声场估计有分歧 · 上下未确认'
                estimate=(1-weight)*estimate+weight*delay_el
        if abs(estimate)>ANGLE+8:
            self.last=None
            out.update(el=None,meter_warning='超出一米标定范围，无法可靠估计')
            return out
        out['el']=self.last=estimate
        if not matched:
            out['meter_warning']='声场与标定差异较大 · 仅供参考'
        elif abs(spectral-srp)>15 or row.get('weak_peak') or len(self.history)<3 or abs(estimate)>ANGLE+3:
            out['meter_warning']='一米估计 · 方向或高度仍需确认'
        return out
