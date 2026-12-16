"""Simulation only. No measured microphone positions or hardware results."""
import direction as d,numpy as np
rng=np.random.default_rng(42)
xyz=np.vstack([d.HEAD,[3,18,50]])
def sample(src):
 lags=d.S*np.linalg.norm(xyz-src,axis=1)+[0,0,0,29]
 x=d.signal.sosfilt(d.signal.butter(4,4000,fs=24000,output='sos'),rng.normal(size=11500))*140
 y=np.column_stack([np.interp(np.arange(500,10740)-t,np.arange(len(x)),x) for t in lags])
 return d.delays(y+rng.normal(size=y.shape)*6)
src=np.array([0,1000,0])
dist=np.linalg.norm(xyz-src,axis=1)
cal=sample(src)-d.S*np.array([dist[j]-dist[i] for i,j in d.PAIRS])
res=[]
for az in range(0,360,30):
 for el in [-60,-30,0,30,60]:
  a,b=np.radians([az,el])
  v=np.array([np.sin(a)*np.cos(b),np.cos(a)*np.cos(b),np.sin(b)])
  u,w=d.locate(sample(v*1000),xyz,cal)
  res.append([az,el,u,w,abs((u-az+180)%360-180),abs(el-w)])
print(len(res),np.percentile(np.array(res)[:,4:],[50,95,100],axis=0))
