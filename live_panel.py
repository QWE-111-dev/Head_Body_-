import json,queue,threading,time,traceback,os
import tkinter as tk
from tkinter import ttk,messagebox
from panel import Panel,BG,INK,TEAL
from stream import run,ROOT
from live_engine import Engine
from left_reference import FILE

def display_pitch(row):
    prefix='held_' if 'held_az' in row else ''
    el=row[prefix+'el']
    if row.get('spatial'):
        label='接近正上方' if el>=80 else '接近正下方' if el<=-80 else '全空间估计'
        if row.get('spatial_warning'):return el,label+' · '+row['spatial_warning']
        return el,None
    if row.get('meter_sector') or row.get('meter_warning'):
        return el,row.get('meter_warning')
    if row.get('local_front') or row.get('local_left') or row.get('local_warning'):
        return el,row.get('local_warning')
    if row.get('left_below_candidate'):
        return row.get('tentative_el'),'疑似左下 · 录音相似，俯仰度数未确认'
    if row.get('pitch_held') or prefix:return el,None
    if el is None:return None,row.get('pitch_warning','俯仰暂不可用')
    raw=row.get('original_el')
    if raw is None or el is None or abs(row[prefix+'az']-270)>35:
        return el,None
    # Near level, the two known left-side heights overlap. A raw SRP
    # estimate near -16 degrees has also occurred at the same height.
    if abs(el)<=6 or (raw<-18.5 and el>0):
        if raw<-18.5 and el>0:
            return el,'上下未确认 · 原始估计偏下，校准后偏上'
        return el,'上下未确认 · 左侧同高和下方的测量范围重叠'
    return el,None

class Live:
    def plot(self,az=None,el=None,held=False,pitch_held=False,uncertain=False):
        self.uncertain=uncertain
        self.target=(az,el)
        self.held=held
        self.shown=self.target
        self.pitch_held=pitch_held
        Panel.plot(self,az,el,held,pitch_held,uncertain)

    def animate(self):
        if self.target[1] is not None and not self.held and self.shown!=self.target:
            def step(a,b):
                if a is None or b is None:return b
                delta=(b-a+180)%360-180
                return b if abs(delta)<.3 or abs(delta)>65 else a+.55*delta
            az,el=map(step,self.shown,self.target)
            self.shown=(None if az is None else az%360,el)
            Panel.plot(self,*self.shown,pitch_held=self.pitch_held,uncertain=self.uncertain)
        self.w.after(30,self.animate)

    def display_row(self,x):
        self.last=time.monotonic()
        if 'az' in x:
            el,warning=display_pitch(x)
            x=dict(x,el=el)
            self.expires=x['timestamp']+.56
            self.target=(x['az'] if x['el'] is None or abs(x['el'])<70 else None,x['el'])
            stale=x.get('pitch_held',False)
            uncertain=bool(warning and el is not None)
            if uncertain and x.get('local_warning'):
                if '超出' in warning or '超过' in warning:uncertain='超出标定'
                elif '分歧' in warning:uncertain='估计分歧'
                elif '时延' in warning:uncertain='时延不稳'
            if uncertain and x.get('spatial_warning'):
                uncertain={'两种俯仰估计差异较大':'估计分歧','四路信号相关性较弱':'相关性弱',
                           '多个方向评分接近':'方向不明','俯仰变化较快':'变化较快',
                           '超出局部标定范围':'未标定'}.get(x['spatial_warning'],True)
            if self.held or self.shown[1] is None or el is None or self.pitch_held!=stale or self.uncertain!=uncertain:
                self.plot(*self.target,pitch_held=stale,uncertain=uncertain)
            self.msg.config(text='俯仰暂不可用' if x['el'] is None else '灰色为上次俯仰' if stale else
                            '相对俯仰 · 以手机高出底部三麦 1 厘米为参考' if 'original_el' in x else '实时方向估计')
            if x.get('local_left'):self.msg.config(text='左侧三点标定 · 水平距离 30 厘米 · 底部三麦同高为零')
            if x.get('local_front'):self.msg.config(text='正前方三点标定 · 水平距离 30 厘米 · 底部三麦同高为零')
            if x.get('spatial'):
                label='接近正上方' if el>=80 else '接近正下方' if el<=-80 else '全空间估计'
                self.msg.config(text=label+(' · 接近垂直，水平角不显示' if abs(el)>=70 else ' · 未作该位置的精度标定'))
            if x.get('meter_sector'):
                sector='左侧' if x['meter_sector']=='left' else '后方'
                self.msg.config(text=f'{sector}一米标定 · 底部三麦同高为零')
            if warning:self.msg.config(text=warning)
        elif 'held_az' in x and time.time()<getattr(self,'expires',0):
            el,_=display_pitch(x)
            self.plot(x['held_az'] if el is None or abs(el)<70 else None,el,True)
            self.msg.config(text='灰色箭头为上次方向 · '+x['status'])
        else:
            self.plot()
            self.msg.config(text=x['status'])
    def __init__(self,w):
        self.w=w
        self.q=queue.Queue()
        self.busy=False
        self.folder=ROOT/'runs'
        self.last=0
        w.title('四麦实时方向  ·  Head + Body  ·  SRP-PHAT  ·  V4.1')
        w.configure(bg=BG)
        def label(txt,size=11,color=INK):
            l=tk.Label(w,text=txt,bg=BG,fg=color,font=('Microsoft YaHei UI',size))
            l.pack(pady=4)
            return l
        label('声音从哪里来？',20)
        label('四麦实时预览    /    正前方 0°    ·    正右方 90°    ·    向上为正    /    只估计方向',11,TEAL)
        self.msg=label('点击开始，等待提示后保持安静约 3 秒',14,TEAL)
        self.c=tk.Canvas(w,width=760,height=232,bg='white',highlightthickness=0)
        self.c.pack(padx=18,pady=6)
        self.plot()
        self.db=label('MIC1  —        MIC2  —        MIC3  —        圆麦  —')
        self.stats=label('分析窗口 0.5 秒   ·   目标更新间隔 0.128 秒   ·   每轮最长约 60 秒',10)
        self.trim=tk.BooleanVar(value=True)
        self.trim_box=ttk.Checkbutton(w,text='四向相对俯仰（双板适配模式，以这次手机高度为零点）',variable=self.trim)
        self.trim_box.pack()
        self.lower=tk.BooleanVar(value=False)
        self.lower_box=ttk.Checkbutton(w,text='实验性左下方录音匹配（仅限原摆位，需双板适配和四向相对俯仰）',variable=self.lower)
        if FILE.is_file():self.lower_box.pack()
        bar=tk.Frame(w,bg=BG)
        bar.pack(pady=8)
        self.margin=tk.IntVar(value=5)
        tk.Label(bar,text='高于背景声 (dB)',bg=BG).pack(side='left')
        self.spin=ttk.Spinbox(bar,from_=1,to=20,width=4,textvariable=self.margin)
        self.spin.pack(side='left',padx=6)
        self.mode=tk.StringVar(value='近场30厘米')
        self.combo=ttk.Combobox(bar,width=13,values=['近场30厘米','全空间测向','一米标定','左侧30厘米','双板适配','旧版频带'],state='readonly',textvariable=self.mode)
        self.combo.pack(side='left',padx=6)
        self.combo.bind('<<ComboboxSelected>>',self.sync_options)
        self.sync_options()
        self.go=ttk.Button(bar,text='开始实时测向',command=self.start)
        self.go.pack(side='left',padx=6)
        self.halt=ttk.Button(bar,text='停止',command=self.stop,state='disabled')
        self.halt.pack(side='left',padx=6)
        ttk.Button(bar,text='查看记录',command=lambda:os.startfile(self.folder)).pack(side='left')
        label('实验预览 · 高仰角及反射环境可能偏差较大。请勿同时启动短录，停止恢复完成前请勿拔线。',10,'#965218')
        w.protocol('WM_DELETE_WINDOW',self.close)
        w.after(30,self.animate)
        w.after(50,self.poll)

    def sync_options(self,event=None):
        state='normal' if self.mode.get()=='双板适配' else 'disabled'
        self.trim_box.config(state=state)
        self.lower_box.config(state=state)
        if self.mode.get()=='近场30厘米':
            self.msg.config(text='前方和左侧 30 厘米 · 开始后安静 3 秒 · 其他方向未标定')
        elif self.mode.get()=='全空间测向':
            self.msg.config(text='全空间测向 · 开始后安静 3 秒 · 接近垂直时只显示俯仰')
        elif self.mode.get()=='一米标定':
            self.msg.config(text='左侧和后方一米 · 先安静 3 秒再播放 · 其他方位未标定')
        elif self.mode.get()=='左侧30厘米':
            self.msg.config(text='左侧 30 厘米三点标定 · 其他方位沿用四向相对俯仰')
        else:self.msg.config(text='点击开始，等待提示后保持安静约 3 秒')

    def close(self):
        if self.busy:self.stop()
        else:self.w.destroy()
    def start(self):
        try:
            margin=self.margin.get()
            if not 1<=margin<=20:raise ValueError()
        except (tk.TclError,ValueError):
            messagebox.showerror('门槛','请填写 1 至 20 的整数')
            return
        self.busy=True
        self.cancel=threading.Event()
        self.last=0
        self.plot()
        self.msg.config(text='连接双板，请保持安静')
        for b in (self.go,self.combo,self.spin,self.trim_box,self.lower_box):b.config(state='disabled')
        self.halt.config(state='normal')
        mode=self.mode.get()
        threading.Thread(target=self.worker,args=(margin,mode,self.trim.get(),self.lower.get())).start()

    def stop(self):
        self.cancel.set()
        self.halt.config(state='disabled')
        self.msg.config(text='正在停止并恢复双板，请勿拔线')
        self.plot()
    def worker(self,margin,mode,trim,lower):
        classic=mode=='旧版频带'
        local=mode=='左侧30厘米'
        def note(s):
            if s.startswith(str(ROOT)):self.folder=ROOT/'runs'/os.path.basename(s)
            else:self.q.put(('note',s))
        try:
            engine=Engine(lambda row:self.q.put(('row',row)),margin,classic,relative=trim or local,
                          lower_reference=lower,local_left=local,meter=mode=='一米标定',
                          full=mode=='全空间测向',near=mode=='近场30厘米')
            try:
                p=run(750,self.cancel,note,engine.push)
            finally:
                if self.folder!=ROOT/'runs':
                    (self.folder/'directions.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in engine.rows))
            (p/'session.json').write_text(json.dumps(dict(margin=margin,classic=classic,relative_pitch=engine.pitch is not None,windows=len(engine.rows),
                lower_reference=engine.matcher is not None,local_left=engine.local_left,
                meter=engine.meter is not None and not engine.near,full_space=engine.full,near=engine.near,
                markers=len(engine.bt),noise=None if engine.solver.noise is None else engine.solver.noise.tolist())))
            if not engine.rows and not self.cancel.is_set():raise RuntimeError('没有有效窗口，请检查同步线和 Body 数据')
            self.q.put(('done',f'已停止，处理 {len(engine.rows)} 个窗口'))
        except Exception as exc:
            if self.folder!=ROOT/'runs':(self.folder/'live-error.txt').write_text(traceback.format_exc(),encoding='utf8')
            self.q.put(('error',str(exc)))
    def poll(self):
        while not self.q.empty():
            typ,x=self.q.get()
            if typ=='row':
                if self.cancel.is_set() or time.time()-x['timestamp']>.7:continue
                self.display_row(x)
                self.db.config(text='     '.join(f'{n}   {v:.1f} dBFS' for n,v in zip(['MIC1','MIC2','MIC3','圆麦'],x['db'])))
                self.stats.config(text=f"圆麦 {x['clock_hz']:.1f} Hz    ·    计算 {x['compute_ms']:.1f} ms    ·    已分析 {x['frame']/24000:.1f} 秒")
            elif typ=='note':
                self.last=0
                self.plot()
                self.msg.config(text=x)
                if x.startswith('Head'):self.stats.config(text=x)
            else:
                self.last=0
                self.busy=False
                self.plot()
                self.go.config(state='normal')
                self.combo.config(state='readonly')
                self.spin.config(state='normal')
                self.sync_options()
                self.halt.config(state='disabled')
                self.msg.config(text=x if typ=='done' else '采集未完成，详见记录')
                if typ=='error':messagebox.showerror('实时采集',x)
        if self.held and time.time()>=self.expires:
            self.plot()
            self.msg.config(text='等待可靠方向')
        if self.last and time.monotonic()-self.last>.7:
            self.last=0
            self.plot()
            self.msg.config(text='数据过期，等待新窗口')
        self.w.after(50,self.poll)

if __name__=='__main__':
    import sys
    root=tk.Tk()
    app=Live(root)
    if '--test' in sys.argv:root.after(200,app.start)
    root.mainloop()
