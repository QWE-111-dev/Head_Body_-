"""30 cm horizontal distance. Separate calibrations for front and left."""
from collections import deque
from math import atan2, degrees
from statistics import median
from pitch import left_at_30cm

# First 42 post-background windows, 20261217 012117, 012023, 012157.
FRONT_SRP=(19.126,34.892,45.660)
FRONT_DELAY=(-.501,.292,.881)
LIMIT=degrees(atan2(20,30))

def convert(value,anchors):
    low,zero,high=anchors
    return LIMIT*(value-zero)/((high-zero) if value>=zero else (zero-low))

class NearPitch:
    def __init__(self):
        self.values=deque(maxlen=5)

    def reset(self):
        self.values.clear()

    def apply(self,row):
        az=row['az']
        raw=row['original_el']
        if abs(raw)>=60 or abs((az+180)%360-180)>30:
            self.reset()
            if 240<=az<=280 and abs(raw)<60:
                left=left_at_30cm(row)
                if left.get('local_left'):return left
            return None
        # Far outside the observed SRP interval the local model cannot extrapolate.
        if raw<9 or raw>52:
            self.reset()
            return dict(row,el=raw,pitch_held=False,local_warning='超出正前方标定区间 · 仅显示原始估计')
        srp=convert(raw,FRONT_SRP)
        result=dict(row,local_front=True,near_srp=srp,relative_before_near=row['el'],pitch_held=False)
        estimate=srp
        if row.get('closure_error',1)<=.3 and 'vertical_samples' in row:
            delay=convert(row['vertical_samples'],FRONT_DELAY)
            result['near_delay']=delay
            if abs(delay-srp)<=12:
                estimate=.7*delay+.3*srp
            else:
                result['local_warning']='正前方两种估计有分歧 · 仅供参考'
        else:
            result['local_warning']='正前方时延复核未通过'
        if self.values and abs(estimate-self.values[-1])>18:self.reset()
        self.values.append(estimate)
        result['el']=median(self.values)
        if abs(result['el'])>LIMIT+4:
            result['local_warning']='超出正前方实测高度 · 外推值仅供参考'
        elif row.get('weak_peak') or row.get('score',0)<.5:
            result['local_warning']='正前方方向峰不明确'
        return result
