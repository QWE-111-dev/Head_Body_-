"""固定阵列的三方向校准。只使用手机前、左、右各第一轮。"""
from pathlib import Path
import json
import numpy as np
from scipy.io import wavfile
import direction as d

ROOT=Path(__file__).resolve().parent
PROFILE=ROOT/'field-profile.json'
TRIALS={
    'front':['20261215-162309-804240','20261215-162328-102352'],
    'left':['20261215-162418-469807','20261215-162436-521915'],
    'right':['20261215-162556-508210','20261215-162614-820602'],
    'above':['20261215-162739-685850','20261215-162758-016142']}
# Pair differences from the three delays relative to MIC1.
M=np.array([np.eye(4)[j,1:]-np.eye(4)[i,1:] for i,j in d.PAIRS])
def project(x):
    return M@np.linalg.lstsq(M,x,rcond=None)[0]

def fit(front,left,right,xyz):
    # Opposite horizontal directions cancel to first order. Preserve the
    # measured height; response columns are in samples, not physical positions.
    bias=project((left+right)/2)
    A=np.column_stack([project((left-right)/2),bias-project(front),
                       d.baselines(np.asarray(xyz))[:,2]])
    if not np.isfinite(A).all() or np.linalg.cond(A)>10:
        raise ValueError('校准方向不充分')
    return dict(bias=bias.tolist(),response=A.tolist(),xyz=xyz,
                runs={k:TRIALS[k][0] for k in ('front','left','right')})

def estimate(lag,profile):
    lag=np.asarray(lag)
    if lag.shape!=(6,) or not np.isfinite(lag).all() or max(abs(lag-project(lag)))>.3:
        raise ValueError('麦克风之间的时延不一致')
    A=np.asarray(profile['response'])
    v=np.linalg.lstsq(A,np.array(profile['bias'])-lag,rcond=None)[0]
    norm=np.linalg.norm(v)
    horizontal=np.linalg.norm(v[:2])
    if not .75<=norm<=1.25:
        raise ValueError('方向向量长度异常，角度不可靠，请固定声源重测')
    if abs(v[2])>horizontal:
        # No validated high-elevation references. Suppress precise bearings.
        return dict(region='偏上' if v[2]>0 else '偏下',vector=v.tolist())
    return dict(angles=[float(np.degrees(np.arctan2(v[0],v[1]))%360),
                        float(np.degrees(np.arctan2(v[2],horizontal)))],vector=v.tolist())

def read(run):
    p=ROOT/'runs'/run
    meta=json.loads((p/'audio.json').read_text())
    fs,x=wavfile.read(p/'aligned-mic1234.wav')
    if fs!=d.RATE or x.shape!=(10240,4) or meta['markers']!=500 or meta['order']!=['MIC1','MIC2','MIC3','INMP441 inverted']:
        raise ValueError('回放通道布局或时标不匹配')
    return d.delays(x.astype(float))

def replay():
    original=json.loads((ROOT/'runs'/TRIALS['front'][0]/'phone-trial.json').read_text())
    profile=fit(*(read(TRIALS[k][0]) for k in ('front','left','right')),original['xyz'])
    results={}
    for name,runs in TRIALS.items():
        for run in runs:
            if run in profile['runs'].values():continue
            item=results[run]={'placement':name}
            try:
                lag=read(run)
                try:item['old']=d.locate(lag,np.array(original['xyz']),np.array(original['bias']))
                except ValueError as e:item['old']=str(e)
                item.update(estimate(lag,profile))
            except ValueError as e:item['rejected']=str(e)
    return profile,results

if __name__=='__main__':
    profile,results=replay()
    print(json.dumps(results,ensure_ascii=False,indent=2))
    if not PROFILE.exists():
        with PROFILE.open('x') as f:json.dump(profile,f,indent=2)
    elif json.loads(PROFILE.read_text())!=profile:
        raise ValueError('现场校准文件与复算结果不同，已保留原文件')

