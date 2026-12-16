"""Relative pitch for the continuous four-channel firmware only."""
import numpy as np
import direction as d

# For each same-height sector, median of projected delays (2,3,4 relative to 1).
# 20261216-182116-155348-stream, seconds [9,11), [17,20), [28,29.5), [33.5,35).
REFERENCE=np.array([[.51848931,1.58327480,26.30393292],
                    [1.96293491,.73385361,25.86379546],
                    [-2.02517191,-1.10471536,25.55397420],
                    [.28915109,-1.30920914,25.45621773]])
M=np.array([np.eye(4)[j,1:]-np.eye(4)[i,1:] for i,j in d.PAIRS])
PINV=np.linalg.pinv(M)
W=np.linalg.lstsq(np.column_stack((REFERENCE[:,:2],np.ones(4))),REFERENCE[:,2],rcond=None)[0]

def estimate(lag):
    lag=np.asarray(lag)
    delays=PINV@lag
    if not np.isfinite(delays).all() or max(abs(M@delays-lag))>.3:
        raise ValueError('时延不一致')
    # Subtract the predicted horizontal delay, leaving the vertical baseline.
    sine=(W[0]*delays[0]+W[1]*delays[1]+W[2]-delays[2])/(50*d.S)
    if abs(sine)>1.05:raise ValueError('超出高度范围')
    return float(np.degrees(np.arcsin(np.clip(sine,-1,1))))

def left_at_30cm(row):
    """Local calibration only, 20261217 runs 001925, 001709, 002008."""
    prefix='held_' if 'held_az' in row else ''
    az=row.get(prefix+'az')
    raw=row.get('original_el')
    if az is None or raw is None or not 240<=az<=280:return row
    key=prefix+'el'
    rel=row[key]
    target=float(np.degrees(np.arctan2(20,30)))
    def convert(x,low,zero,high):
        return target*(x-zero)/((high-zero) if x>=zero else (zero-low))
    # Do not extrapolate large angles or treat the calibration endpoints as clamps.
    estimate=convert(raw,-35.091,-15.993,39.094)
    if abs(estimate)>45:return dict(row,local_warning='超出左侧标定范围')
    out=dict(row,relative_before_local=rel,local_left=True)
    out[key]=estimate
    if rel is None or row.get('pitch_held'):
        out['local_warning']='仅原始方向可用，缺少时延复核'
        if not prefix:out['pitch_held']=False
    else:
        check=convert(rel,-11.379,7.182,43.929)
        out['local_check']=check
        if abs(check-estimate)>12:out['local_warning']='两种俯仰估计分歧较大'
    if abs(estimate)>target+3:out['local_warning']='超过实测高度范围'
    return out

class Pitch:
    def __init__(self):
        self.last=None
        self.age=0

    def apply(self,row,a,diagnostics=False):
        if 'az' not in row and 'held_az' not in row:
            self.last=None
            return row
        held='held_az' in row
        key='held_el' if held else 'el'
        out=dict(row,original_el=row[key])
        if not held:
            try:
                lag=d.delays(a)
                if diagnostics:
                    delays=PINV@lag
                    out['closure_error']=float(max(abs(M@delays-lag)))
                    out['vertical_samples']=float(W@[delays[0],delays[1],1]-delays[2])
                raw=estimate(lag)
                out['relative_raw']=raw
                self.last=raw if self.last is None else .55*raw+.45*self.last
                self.age=0
                out[key]=self.last
                return out
            except ValueError as exc:
                out['pitch_warning']=str(exc)
        self.age+=1
        if self.age>3:self.last=None
        out[key]=self.last
        out['pitch_held']=self.last is not None
        return out
