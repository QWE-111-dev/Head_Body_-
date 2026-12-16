import tkinter as tk
from tkinter import ttk, messagebox
import threading, queue, json, time, os, traceback
import numpy as np
import capture, direction as d
import field as site_calibration

ROOT=capture.ROOT
CFG=ROOT/'calibration.json'
BG='#eff4f8'
INK='#12344a'
TEAL='#00776d'
class Panel:
    def __init__(self,w):
        self.w=w
        w.title('四麦声源方向  •  Head + Body  ·  现场校准版')
        w.configure(bg=BG)
        w.protocol('WM_DELETE_WINDOW',self.close)
        self.q=queue.Queue()
        self.busy=False
        self.last=ROOT/'runs'
        def label(s,size=11,color=INK,bold=False):
            x=tk.Label(w,text=s,bg=BG,fg=color,font=('Microsoft YaHei UI',size,'bold' if bold else 'normal'))
            x.pack(pady=3)
            return x
        label('四麦声源方向',20,INK,True)
        label('Head 三麦  +  Body 圆麦     /     同步短录 · 每轮约 17 秒     /     前方 0°，向右 90°，向上为正',10)
        self.msg=label('可先点「四麦检查」验证采集',13,TEAL,True)
        self.c=tk.Canvas(w,width=760,height=232,bg='white',highlightthickness=0)
        self.c.pack(padx=20,pady=6)
        self.plot()
        self.level=label('MIC1  —         MIC2  —         MIC3  —         圆麦  —',11)
        label('坐标单位为毫米。以 MIC1 为原点，向右为 X 正向，向前为 Y 正向。请核对旧照片估算值。',10)
        bar=tk.Frame(w,bg=BG)
        bar.pack(pady=4)
        self.fields=[]
        self.site=json.loads(site_calibration.PROFILE.read_text()) if site_calibration.PROFILE.exists() else None
        cfg=self.site or (json.loads(CFG.read_text()) if CFG.exists() else {})
        for i,row in enumerate(cfg.get('xyz',[[0,0,0],[-9,31,0],[16.5,25,0],['','',50]])):
            tk.Label(bar,text=['MIC1','MIC2','MIC3','圆麦'][i],bg=BG,fg=INK).grid(row=0,column=i*4,columnspan=4)
            for j,value in enumerate(row):
                field=ttk.Entry(bar,width=6,justify='center')
                field.insert(0,str(value))
                field.grid(row=1,column=i*4+j,padx=2)
                self.fields.append(field)
            tk.Label(bar,text='  ',bg=BG).grid(row=1,column=i*4+3)
        label('每组依次为 X、Y、Z。校准时把单个声源放在阵列正前方约 1 米、与三麦同高，持续播放沙沙声。',10)
        self.use_site=tk.BooleanVar(value=bool(self.site))
        if self.site:
            self.selector=ttk.Checkbutton(w,text='使用本机前、左、右三方向校准（仅适用于当前固定阵列）',
                            variable=self.use_site,command=self.switch)
            self.selector.pack()
        self.status=label('已载入现场校准，直接点「测一次方向」' if self.site else
                          ('已保存校准' if cfg else '还未校准 · 可直接检查四麦'),10,'#99591b')
        actions=tk.Frame(w,bg=BG)
        actions.pack(pady=8)
        self.buttons=[]
        for mode,title in enumerate(['四麦检查','正前方校准','测一次方向','查看记录']):
            b=ttk.Button(actions,text=title,width=16,command=lambda m=mode:self.start(m))
            b.pack(side='left',padx=5)
            self.buttons.append(b)
        label('实验预览 · 仅分析约 0.43 秒的重叠音频。采集时请勿拔线或关闭程序。',10)
        self.w.after(100,self.poll)

    def plot(self,az=None,el=None,held=False,pitch_held=False,uncertain=False):
        c=self.c
        c.delete('all')
        for x,title,angle in [(190,'水平角',az),(570,'俯仰角',el)]:
            tentative=x==570 and uncertain and not (held or pitch_held)
            if tentative:title+='（'+(uncertain if isinstance(uncertain,str) else '低可信')+'）'
            c.create_text(x,22,text=title+'   '+('—' if angle is None else f'{angle:.1f}°'),fill='#aa5500' if tentative else INK,font=('Microsoft YaHei UI',14,'bold'))
            for r in [35,70]: c.create_oval(x-r,130-r,x+r,130+r,outline='#ccdce5')
            c.create_line(x-72,130,x+72,130,fill='#ccdce5')
            c.create_line(x,58,x,202,fill='#ccdce5')
            for dx,dy,t in [(0,-84,'前' if x==190 else '上'),(0,85,'后' if x==190 else '下'),(-92,0,'左' if x==190 else ''),(92,0,'右' if x==190 else '水平')]:
                c.create_text(x+dx,130+dy,text=t,fill=INK)
            if angle is not None:
                a=np.radians(90-angle if x==190 else angle)
                c.create_line(x,130,x+70*np.cos(a),130-70*np.sin(a),arrow='last',width=5,
                              fill='#889aaa' if held or (x==570 and pitch_held) else '#bf6500' if tentative else TEAL)
    def close(self):
        if self.busy: messagebox.showinfo('请稍候','请等本轮恢复两块板后再关闭。')
        else: self.w.destroy()

    def switch(self):
        cfg=self.site if self.use_site.get() else (json.loads(CFG.read_text()) if CFG.exists() else None)
        if cfg:
            for e,v in zip(self.fields,np.ravel(cfg['xyz'])):
                e.delete(0,'end')
                e.insert(0,str(v))
        self.status.config(text='现场三方向校准' if self.use_site.get() else '单方向校准模式')

    def start(self,mode):
        if mode==3:
            os.startfile(self.last)
            return
        xyz=cal=None
        if mode==1 and self.use_site.get():
            self.msg.config(text='已载入现场校准。若要单独校准正前方，请先取消勾选。')
            return
        if mode:
            try:
                xyz=np.array([float(e.get()) for e in self.fields]).reshape(4,3)
                if not np.isfinite(xyz).all() or np.linalg.cond(d.baselines(xyz))>10: raise ValueError()
            except ValueError:
                self.msg.config(text='请填好四个声孔的三维坐标，圆麦不能和其余三只共面')
                return
            if mode==2:
                cfg=self.site if self.use_site.get() else (json.loads(CFG.read_text()) if CFG.exists() else {})
                if cfg.get('xyz')!=xyz.tolist():
                    self.msg.config(text='请先按当前坐标完成正前方校准')
                    return
                cal=cfg if self.use_site.get() else np.array(cfg['bias'])
        self.busy=True
        if self.site:self.selector.config(state='disabled')
        self.mode=mode
        self.plot()
        self.level.config(text='正在连接 Head 和 ST-Link…')
        self.msg.config(text='准备中，请保持设备连接')
        for b in self.buttons+self.fields: b.config(state='disabled')
        threading.Thread(target=self.worker,args=(mode,xyz,cal)).start()

    def worker(self,mode,xyz,cal):
        try:
            def note(s):
                self.q.put(('note',s))
            p=capture.capture(note)
            a,m=d.aligned(p)
            self.q.put(('audio',m))
            result={'mode':mode,'xyz':None if xyz is None else xyz.tolist()}
            if mode:
                lag=d.delays(a)
                result['lags']=lag.tolist()
                if mode==1:
                    # Known source 1 metre in front of MIC1.
                    distances=np.linalg.norm(xyz-xyz[0]-[0,1000,0],axis=1)
                    bias=lag-d.S*np.array([distances[j]-distances[i] for i,j in d.PAIRS])
                    if max(abs(bias[[0,1,3]]))>1.1 or np.ptp(bias[[2,4,5]])>1.4:
                        raise ValueError('校准声源位置与坐标不符，请核对正前方与麦序')
                    result.update(bias=bias.tolist(),run=p.name)
                    tmp=p/'new.json'
                    tmp.write_text(json.dumps(result))
                    tmp.replace(CFG)
                elif isinstance(cal,dict):
                    result['profile']=cal
                    result.update(site_calibration.estimate(lag,cal))
                else:
                    result['angles']=d.locate(lag,xyz,cal)
                    result['bias']=cal.tolist()
            (p/'result.json').write_text(json.dumps(result,indent=2))
            self.q.put(('done',result))
        except Exception as e:
            self.q.put(('error',(str(e),traceback.format_exc())))

    def poll(self):
        while not self.q.empty():
            kind,v=self.q.get()
            if kind=='note':
                if v.startswith('正在采样'):
                    self.t=time.monotonic()
                elif v.startswith('正在恢复'):
                    self.t=None
                    self.msg.config(text=v)
                else: self.last=ROOT/'runs'/os.path.basename(v)
            elif kind=='audio':
                self.level.config(text='有效值    '+'      '.join(f'{s}   {x:.1f}' for s,x in zip(['MIC1','MIC2','MIC3','圆麦'],v['rms'])))
                self.status.config(text=f"同步标记 500 / 500   ·   圆麦 {v['body_rate']:.1f} Hz   ·   位时钟迟到 {v['late']} 次，角度仅供试测")
            else:
                self.busy=False
                if self.site:self.selector.config(state='normal')
                self.t=None
                for b in self.buttons+self.fields: b.config(state='normal')
                if kind=='error':
                    self.msg.config(text='本轮未出结果，请查看记录')
                    if self.last.is_dir(): (self.last/'error.txt').write_text(v[1],encoding='utf-8')
                    messagebox.showerror('本轮未完成',v[0][:550])
                else:
                    self.msg.config(text=['四路数据已读回，请查看各路有效值','校准完成，可移动声源后测方向','本轮估计 · 非实时跟踪'][self.mode])
                    if 'angles' in v:self.plot(*v['angles'])
                    if 'region' in v:self.msg.config(text='声源'+v['region']+' · 高俯仰角尚未标定，暂不显示度数')
        if getattr(self,'t',None):
            t=time.monotonic()-self.t
            self.msg.config(text=f'请固定声源，{int(8-t)+1} 秒后开始发声' if t<8 else '现在请持续发声，保持声源位置不动')
        self.w.after(100,self.poll)

if __name__=='__main__':
    w=tk.Tk()
    Panel(w)
    w.mainloop()
