"""Head/Body synchronous short captures. +y forward, +x right, +z up."""
import json, re, zlib
import numpy as np
from scipy import signal, optimize
from scipy.io import wavfile

RATE=24000
S=RATE/343000
HEAD=np.array([[0.,0,0],[-9,31,0],[16.5,25,0]])
PAIRS=[(i,j) for i in range(4) for j in range(i+1,4)]

def aligned(p):
    lines=(p/'marks.txt').read_text().splitlines()
    hdr=next(l for l in lines if l.startswith('CLOCK_DUMP')).split()
    _,hz,div,nh,nb,lh,lb,count=hdr
    t,u=[np.array([int(l[2:]) for l in lines if l.startswith(c+' ')]) for c in 'HB']
    if (hz,div,lh,lb)!=('80000000','120','0','0') or len(t)!=int(nh) or len(u)!=int(nb) or len(u)!=500:
        raise ValueError('时标不完整')
    if len(t)<1000 or max(abs(np.diff(t)-793333.33))>80 or max(abs(np.diff(u)-1600000))>32000 or u[0]<t[0] or u[-1]>t[-1]:
        raise ValueError('时标间隔异常')
    _,n,errors,size,crc=(p/'header.txt').read_text().split()
    raw=(p/'head.bin').read_bytes()
    n=int(n)
    if len(raw)!=int(size) or int(errors) or int(count)!=n*4096 or zlib.crc32(raw)!=int(crc):
        raise ValueError('Head 数据校验失败')
    h=np.roll(np.frombuffer(raw,'<i2').reshape(-1,3),-512*(n%26),axis=0).astype(float)
    b=np.fromfile(p/'body-mic-samples.bin','<i2').astype(float)
    log=(p/'body.log').read_text(errors='replace')
    if len(b)!=8000 or 'BODY_RESTORED=1' not in log or 'markers=500 ' not in log: raise ValueError('Body 记录异常')
    # 238 WS frames per decimated edge. Arbitrary fixed phase absorbed by calibration.
    f=np.interp(u,t,np.arange(len(t))*238)+119-512*(n-26)
    if not 10500<f[-1]<12500: raise ValueError('录音窗口偏移异常')
    idx=np.arange(256,10496)
    pos=np.interp(idx,f,np.arange(500)*240-112000)
    if pos.min()<16 or pos.max()>7980: raise ValueError('两板录音没有充分重叠')
    y=np.interp(pos*8,np.arange(len(b)*8),signal.resample_poly(b,8,1))
    a=np.column_stack((h[idx],-y))
    wavfile.write(p/'aligned-mic1234.wav',RATE,np.clip(a,-32768,32767).astype('<i2'))
    meta=dict(order=['MIC1','MIC2','MIC3','INMP441 inverted'],rate=RATE,body_rate=round(240*RATE/np.mean(np.diff(f)),3),
              markers=len(u),late=int(re.search(r' late=(\d+)',log)[1]),offset_calibrated=False,
              peak=np.max(abs(a),axis=0).tolist(),rms=a.std(0).round(2).tolist())
    (p/'audio.json').write_text(json.dumps(meta,indent=2))
    flat=np.flatnonzero(np.ptp(a,axis=0)==0)
    if len(flat):
        raise ValueError('通道无信号，采集未通过：'+'、'.join(meta['order'][j] for j in flat))
    return a,meta

def delays(a):
    if np.max(abs(a))>=32767 or min(a.std(0))<2: raise ValueError('音量不足或削波')
    x=signal.sosfiltfilt(signal.butter(4,[450,4250],fs=RATE,btype='bandpass',output='sos'),a,axis=0)
    x=x/np.maximum(x.std(0),1e-8)
    # Common polarity after reversing the Body mic. Search wider for codec delay.
    rows=[]
    for seg in np.array_split(x,4):
        trial=[]
        for i,j in PAIRS:
            k=90 if j==3 else 5
            c=signal.correlate(seg[:,j],seg[:,i],method='fft')/len(seg)
            c=c[len(seg)-1-k:len(seg)+k]
            m=int(c.argmax())
            if m==0 or m==2*k or c[m]<.23: break
            d=.5*(c[m-1]-c[m+1])/(c[m-1]-2*c[m]+c[m+1]-1e-12)
            trial.append(m-k+d)
        if len(trial)==6: rows.append(trial)
    if len(rows)<3: raise ValueError('有效声音不足，请在提示时持续发出宽带声音')
    lag=np.median(rows,axis=0)
    if np.sum(np.max(abs(rows-lag),axis=1)<.65)<3: raise ValueError('时延变化过大，请固定声源再测')
    return lag

def baselines(xyz):
    return np.array([xyz[j]-xyz[i] for i,j in PAIRS])*S

def locate(lag,xyz,cal):
    A=baselines(xyz)
    if np.linalg.cond(A)>10: raise ValueError('阵列几何不适合求俯仰')
    delta=np.array(lag)-cal
    vec=np.linalg.lstsq(A,-delta,rcond=None)[0]
    if not .65<np.linalg.norm(vec)<1.35: raise ValueError('时延与阵列尺寸不符，请复核校准')
    def direction(ab):
        az,el=ab
        return np.array([np.sin(az)*np.cos(el),np.cos(az)*np.cos(el),np.sin(el)])
    init=[np.arctan2(vec[0],vec[1]),np.arctan2(vec[2],np.linalg.norm(vec[:2]))]
    sol=optimize.least_squares(lambda ab:A@direction(ab)+delta,init)
    if max(abs(sol.fun))>.6: raise ValueError('通道间时延不一致，请重测')
    v=direction(sol.x)
    return float(np.degrees(np.arctan2(v[0],v[1]))%360),float(np.degrees(np.arcsin(v[2])))
