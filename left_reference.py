"""Optional local reference match, independent of the horizontal solver."""
from pathlib import Path
import numpy as np

FILE=Path(__file__).with_name('left_reference.npz')
RUNS=[('20261216-182116-155348-stream',17,20),
      ('20261216-184025-031419-stream',14,20)]

def signature(a):
    frames=np.lib.stride_tricks.sliding_window_view(a,512,axis=0)[::256]
    z=np.fft.rfft(frames*np.hanning(512),axis=-1)[:,:,16:96]
    z[:,3,:]*=np.exp(2j*np.pi*26*np.arange(16,96)/512)
    i,j=np.triu_indices(4,1)
    power=(abs(z)**2).mean(axis=0)
    cross=(z[:,i,:]*z[:,j,:].conj()).mean(0)
    coherence=cross/np.maximum(np.sqrt(power[i]*power[j]),1e-12)
    return coherence.reshape(6,10,8).mean(-1)

class Match:
    def __init__(self):
        with np.load(FILE,allow_pickle=False) as data:
            self.refs=data['refs']
        self.count=0

    def apply(self,row,a):
        if 'az' not in row or abs(row['az']-270)>35:
            self.count=0
            return row
        h,b=np.sqrt(np.mean(abs(self.refs-signature(a))**2,axis=(1,2)))
        out=dict(row,level_distance=float(h),lower_distance=float(b))
        # Require absolute similarity AND a clear margin over same-height audio.
        if b<.32 and h-b>.15:
            self.count+=1
        else:
            self.count=0
        if self.count>=2:
            out.update(left_below_candidate=True,el=None,pitch_held=False,
                       tentative_el=None if row.get('pitch_held') else row.get('el'))
        return out

def build():
    from live_engine import Engine
    import stream
    refs=[]
    for name,start,end in RUNS:
        p=stream.ROOT/'runs'/name
        e=Engine()
        samples=[]
        def collect(a,*args):
            t=(e.start-3072)/24000
            if start<=t<end:samples.append(signature(a))
            return {}
        e.solver.analyze=collect
        with (p/'frames.bin').open('rb') as src:
            for i in range(2000):
                pkt=src.read(stream.SIZE)
                if not pkt or (e.start and e.start/24000>end+.2):break
                e.push(p,pkt,stream.parse(pkt,i))
        if len(samples)<15:raise ValueError(name)
        refs.append(np.mean(samples,axis=0))
    with FILE.open('xb') as f:np.savez(f,refs=np.array(refs))

if __name__=='__main__':build()
