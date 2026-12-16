"""SRP-PHAT using the Pico grid and the dual-board pair responses."""
import json
import numpy as np
from scipy import signal
import field, direction as d

FS=16000
NFFT,HOP=512,256
WINDOW,STEP=12000,3072
def levels(a):
    x=a.astype(float)/32768
    bp=signal.sosfilt(signal.butter(4,[500,3000],fs=d.RATE,btype='bandpass',output='sos'),x,axis=0)
    return 20*np.log10(np.maximum(np.sqrt(np.mean(bp[256:]**2,axis=0)),1e-12))

class SRP:
    def __init__(self,profile=None,classic=False,body_offset=0.0,consensus=False,full=False):
        self.consensus=consensus
        self.peaks=[]
        profile=profile or json.loads(field.PROFILE.read_text())
        az,el=np.meshgrid(np.arange(0,360,5),np.arange(-85,90,5))
        a,e=np.radians(az.ravel()),np.radians(el.ravel())
        self.dirs=np.column_stack([np.cos(e)*np.sin(a),np.cos(e)*np.cos(a),np.sin(e)])
        if full:
            # One candidate per pole. Azimuth is undefined there.
            self.dirs=np.vstack((self.dirs,[0.,0.,1.],[0.,0.,-1.]))
        self.classic=classic
        self.bins=np.arange(16,96 if classic else 136)
        delay=np.asarray(profile['bias'])[:,None]-np.asarray(profile['response'])@self.dirs.T
        self.vertical_shift=body_offset/profile['response'][2][2]
        # Cross spectrum Xi conj(Xj) has positive phase when j arrives later.
        phase=(-2j*np.pi*FS/NFFT/d.RATE)*self.bins[:,None,None]*delay
        weights=np.exp(phase).astype(np.complex64)
        self.re,self.im=np.ascontiguousarray(weights.real),np.ascontiguousarray(weights.imag)
        self.previous=None
        self.misses=0
        self.pending=None
        self.noise=None

    def analyze(self,a,margin=8,smooth=True):
        level=levels(a)
        result=dict(db=level.round(1).tolist())
        def reject(reason,hard=False):
            if reason!='方向不明确':self.peaks.clear()
            self.misses+=1
            if hard or self.misses>4:
                self.previous=None
                self.pending=None
            elif self.previous is not None and smooth:
                v=self.previous
                result.update(held_az=float(np.degrees(np.arctan2(v[0],v[1]))%360),
                              held_el=float(np.degrees(np.arcsin(v[2]))),misses=self.misses)
            return dict(result,status=reason)
        if not np.isfinite(a).all() or np.min(np.ptp(a.astype(float),axis=0))==0 or np.max(abs(a.astype(float)))>=32440:
            return reject('通道异常或削波',True)
        tracking=smooth and self.previous is not None
        if self.noise is not None:
            # Gate on three microphones, but never use a missing fourth signal.
            excess=level-self.noise
            gate=max(1.5,margin-2.5) if tracking else margin
            if np.count_nonzero(excess>=gate)<3 or min(excess)<-1 or min(level)<-84:
                return reject('等待声音')
        elif min(level)<-75:return reject('等待声音')
        x=signal.resample_poly(a.astype(float),2,3,axis=0)
        x=signal.sosfilt(signal.butter(4,80,btype='highpass',fs=FS,output='sos'),x,axis=0)[512:]
        frames=np.lib.stride_tricks.sliding_window_view(x,NFFT,axis=0)[::HOP]
        X=np.fft.rfft(frames*np.hanning(NFFT),axis=-1)[:,:,self.bins]
        energy=(abs(X)**2).sum(axis=(1,2))
        X=X[energy>energy.max()*.01]
        if len(X)<5:return reject('有效片段不足')
        X/=np.maximum(abs(X),1e-14)**(1 if self.classic else .35)
        i,j=np.triu_indices(4,1)
        cross=(X[:,i,:]*np.conj(X[:,j,:])).mean(axis=0).T.astype(np.complex64)
        if not self.classic:
            scale=np.sqrt((abs(X[:,i,:])**2).mean((0,2))*(abs(X[:,j,:])**2).mean((0,2)))
            cross/=np.maximum(scale,1e-12)
        scores=(np.einsum('fp,fpg->g',cross.real,self.re)-np.einsum('fp,fpg->g',cross.imag,self.im))/cross.size
        k=int(scores.argmax())
        v=self.dirs[k]
        gap=float(scores[k]-scores[(self.dirs@v)<.7071].max())
        result.update(score=float(scores[k]),gap=gap)
        if self.consensus:
            # Only accept a marginal peak if three successive windows agree.
            if scores[k]<.55 or gap<.003:
                self.peaks.clear()
            else:
                self.peaks=(self.peaks+[v])[-3:]
        if scores[k]<.25 or gap<.012:
            if len(self.peaks)<3 or min(np.array(self.peaks)@v)<.966:
                return reject('方向不明确')
            result['weak_peak']=True
            v=np.mean(self.peaks,axis=0)
            v/=np.linalg.norm(v)
        # Correct only the vertical component. The three Head mics are coplanar.
        if self.vertical_shift:
            v=v.copy()
            v[2]+=self.vertical_shift
            v/=np.linalg.norm(v)
        if tracking:
            dot=float(self.previous@v)
            if dot<.5:
                # Require a second matching observation before a large jump.
                if self.pending is None or self.pending@v<.82:
                    self.pending=v
                    return reject('核对方向变化')
            elif dot>.5:
                alpha=.38 if dot>.966 else .72
                v=(1-alpha)*self.previous+alpha*v
                v/=np.linalg.norm(v)
        self.pending=None
        self.misses=0
        self.previous=v
        az=float(np.degrees(np.arctan2(v[0],v[1]))%360)
        el=float(np.degrees(np.arcsin(v[2])))
        result.update(status='跟踪',az=az,el=el)
        return result

def compare():
    solver=SRP()
    for place,runs in field.TRIALS.items():
        for name in runs:
            a=field.wavfile.read(field.ROOT/'runs'/name/'aligned-mic1234.wav')[1]
            print(place,name,solver.analyze(a,smooth=False))
if __name__=='__main__':compare()
