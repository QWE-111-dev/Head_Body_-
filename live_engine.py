"""Align hardware ticks to rolling PCM windows. Frame offsets match short captures."""
import json,time
import numpy as np
from scipy.signal import resample_poly
from srp import SRP,WINDOW,STEP,levels
import stream
from pitch import Pitch

# Same-height reference at frame 1180821, run 20261216-181135-930604-stream.
# V3 smoothed elevation at 270 degrees was -15.9933 degrees.
def trim_left(row):
    prefix='held_' if 'held_el' in row else ''
    if prefix+'el' not in row:return row
    az,el=row[prefix+'az'],row[prefix+'el']
    distance=abs((az-270+180)%360-180)
    def taper(t):
        u=min(1.,max(0.,t))
        return 1-u*u*(3-2*u)
    # Keep nearby up/down changes. Avoid extrapolating to steep elevations.
    delta=16.*taper(distance/45.)*taper((abs(el)-20.)/40.)
    return {**row,'before_trim_el':el,'trim_deg':delta,prefix+'el':el+delta}

class Engine:
    def __init__(self,emit=lambda row:None,margin=8,classic=False,body_offset=-.38,left_trim=False,relative=False,lower_reference=False,local_left=False,meter=False,full=False,near=False):
        from meter_pitch import MeterPitch
        self.near=near and not classic and body_offset==-.38
        self.full=(full or self.near) and not classic and body_offset==-.38
        meter=meter or self.full
        self.meter=MeterPitch() if meter and not self.near and not classic and body_offset==-.38 else None
        if self.full:
            from spatial import Spatial
            self.meter=Spatial(self.meter)
        if self.meter:
            relative=True
            local_left=lower_reference=False
        self.pitch=Pitch() if relative and not classic else None
        self.local_left=bool(local_left and self.pitch and body_offset==-.38)
        self.matcher=None
        if lower_reference and self.pitch and body_offset==-.38 and not self.local_left:
            from left_reference import Match
            self.matcher=Match()
        self.left_trim=left_trim and not self.pitch and not classic and body_offset==-.38
        # Continuous firmware only. Leave the short-capture profile untouched.
        self.solver=SRP(classic=classic,body_offset=body_offset,consensus=bool(self.meter),full=self.full)
        self.emit=emit
        self.margin=margin
        self.h=np.empty((24000*85,3),dtype='<i2')
        self.b=np.empty(960*750,dtype='<i2')
        self.ht=[]
        self.bt=[]
        self.index=0
        self.start=None
        self.noise=[]
        self.rows=[]
        self.offset=None
        self.wall=None

    def stamp(self,stamps,n,last8,expected,tolerance):
        if n<len(stamps) or n>len(stamps)+8:raise ValueError('同步标记断点')
        for j in range(len(stamps)-n,0):
            tick=last8[j]
            if not stamps:
                if self.offset is None:self.offset=tick
                val=(tick-self.offset)%2**32
            else:
                dt=(tick-self.offset-stamps[-1])%2**32
                if abs(dt-expected)>tolerance:raise ValueError('时钟间隔异常，请检查同步线')
                val=stamps[-1]+dt
            stamps.append(val)

    def push(self,p,pkt,f):
        self.stamp(self.ht,f[3],f[5:13],793333.33,100)
        self.stamp(self.bt,f[4],f[13:21],1600000,32000)
        end=(f[1]+1)*512
        if end>len(self.h):raise ValueError('本轮时间超限')
        self.h[end-512:end]=np.frombuffer(pkt,'<i2',1536,84).reshape(-1,3)
        if len(self.bt)<4:return
        while self.index<min(750,len(self.bt)//4):
            file=p/f'b{self.index}.bin'
            try:
                if file.stat().st_size!=1920: break
                data=file.read_bytes()
            except (FileNotFoundError,PermissionError):break
            if len(data)!=1920:break
            self.b[self.index*960:(self.index+1)*960]=np.frombuffer(data,'<i2')
            self.index+=1
        if self.index<7:return
        # Piecewise interpolation of markers onto WS; 32-bit counters unwrapped above.
        m=min(self.index*4,len(self.bt))
        while m and self.bt[m-1]>self.ht[-1]:m-=1
        if m<2:return
        anchors=np.interp(self.bt[:m],self.ht,np.arange(len(self.ht))*238)+119
        if self.start is None:self.start=int(anchors[0])+96
        if self.start+WINDOW>min(anchors[-1],end):return
        i=self.start
        self.start+=STEP
        pos=np.interp(np.arange(i,i+WINDOW),anchors,np.arange(m)*240)
        lo=int(pos[0])-24
        hi=int(pos[-1])+25
        if lo<0 or hi>self.index*960:raise ValueError('采集区间缺失')
        y=resample_poly(self.b[lo:hi].astype(float),8,1)
        a=np.column_stack([self.h[i:i+WINDOW],-np.interp((pos-lo)*8,np.arange(len(y)),y)])
        if np.min(np.ptp(a,axis=0))==0:raise ValueError('麦克风无信号')
        t=time.perf_counter()
        if len(self.noise)<20:
            self.noise.append(levels(a))
            self.solver.noise=np.median(self.noise,axis=0)
            row=dict(status='测量背景声，请保持安静',db=self.noise[-1].round(1).tolist())
        else:
            row=self.solver.analyze(a,self.margin)
            if self.pitch:row=self.pitch.apply(row,a,diagnostics=bool(self.meter))
            if self.meter:row=self.meter.apply(row,a)
            if self.local_left:
                from pitch import left_at_30cm
                row=left_at_30cm(row)
            if self.matcher:
                row=self.matcher.apply(row,a)
                if row.get('left_below_candidate'):
                    self.pitch.last=None
            if self.left_trim:row=trim_left(row)
        row.update(frame=i,clock_hz=round(240*24000*20/(anchors[-1]-anchors[-21]),2),
                   latency_frames=end-i-WINDOW,compute_ms=round((time.perf_counter()-t)*1000,2),
                   timestamp=time.time())
        self.rows.append(row)
        self.emit(row)

def replay(p,**kw):
    engine=Engine(**kw)
    with (p/'frames.bin').open('rb') as f:
        i=0
        while pkt:=f.read(stream.SIZE):
            engine.push(p,pkt,stream.parse(pkt,i))
            i+=1
    return engine

