"""Transient dual-board capture. Store raw frames for inspection."""
import hashlib, struct, subprocess, time, zlib, threading, re
from datetime import datetime
import serial,queue
import capture as hw
from capture import ROOT, OC

IMAGE=ROOT/'stream-head/build/head_body_clock_probe.bin'
SIZE=3160
MAGIC=b'HBR4'
def verify(src,digest):
    data=src.read_bytes()
    if hashlib.sha256(data).hexdigest()!=digest.lower():raise RuntimeError('文件校验失败 '+src.name)
    return data

def prepare(p,n):
    verify(IMAGE,'F2FBFC5C6D32683A0DE00CCE1E2CCBE9BEF778A5B13AF82F18424EAFED798A40')
    for f,src,h in [
        ('probe.elf',ROOT/'stream-body.elf','BBB71DCF128DEA013881E9936B89D010B7E68A8F33CD367271C7B72F1F304E79'),
        ('run.tcl',ROOT/'stream-body.tcl','0D31B5BDF84DB8CADA9D93A15E9E3D92983D00C67BBBD86825C13CC2FD59CC65'),
        ('body.cfg',hw.BODY/'body-v1-swd.cfg','9dcfd3029e1ec28bdb5736b2be4131ba9112e962a7da184ecddcbc095844abc6')]:
        (p/f).write_bytes(verify(src,h))
    (p/'duration.tcl').write_text(f'set limit {n}\n')

def parse(pkt,seq):
    if len(pkt)!=SIZE or pkt[:4]!=MAGIC:raise ValueError('Head 包头错误 '+str(pkt[:24]))
    if zlib.crc32(pkt[:-4])!=int.from_bytes(pkt[-4:],'little'):raise ValueError('Head CRC 错误')
    fields=struct.unpack_from('<21I',pkt)
    if fields[1]!=seq or fields[2]:raise ValueError(f'Head 断流，预期包 {seq}，收到 {fields[1]}，采集错误计数 {fields[2]}。已停止本轮，请查看记录。')
    return fields

def receive(s,inbox,finish):
    try:
        while not finish.is_set():
            pkt=s.read(SIZE)
            if len(pkt)!=SIZE:raise ValueError('Head 音频包接收超时')
            inbox.put((time.monotonic(),pkt))
    except Exception as exc:
        inbox.put(exc)

def run(n=100,stop=None,note=print,consume=None):
    if not 1<=n<=750:raise ValueError(n)
    p=ROOT/'runs'/datetime.now().strftime('%Y%m%d-%H%M%S-%f-stream')
    p.mkdir(parents=True)
    note(str(p))
    prepare(p,n)
    hw.ready(p,'before.log')
    seq=0
    try:
        hw.rom(p,True,IMAGE)
        time.sleep(.9)
        with serial.Serial(hw.port(),115200,timeout=.6,write_timeout=1) as s, (p/'frames.bin').open('wb') as f, (p/'body.log').open('wb') as log:
            try:s.set_buffer_size(rx_size=524288)
            except (AttributeError,OSError,serial.SerialException):pass
            s.reset_input_buffer()
            s.write(b'?')
            if b'CLOCK_READY' not in s.read_until(b'CLOCK_READY'):raise RuntimeError('Head 未就绪')
            s.write(b'a')
            if b'STREAM_ARMED' not in s.read_until(b'STREAM_ARMED'):raise RuntimeError('Head 未启动')
            s.readline()
            inbox=queue.SimpleQueue()
            finish=threading.Event()
            reader=threading.Thread(target=receive,args=(s,inbox,finish),daemon=True)
            proc=subprocess.Popen([OC/'bin/openocd.exe','-s',OC/'share/openocd/scripts','-f','body.cfg','-f','run.tcl'],cwd=p,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                reader.start()
                note('正在等待双板同步')
                while proc.poll() is None:
                    if stop and stop.is_set() and not (p/'stop').exists():(p/'stop').touch()
                    item=inbox.get(timeout=2)
                    if isinstance(item,Exception):raise item
                    arrived,pkt=item
                    if time.monotonic()-arrived>1.5:raise ValueError('处理积压超过 1.5 秒，停止显示旧方向')
                    fields=parse(pkt,seq)
                    f.write(pkt)
                    seq+=1
                    if consume:consume(p,pkt,fields)
                if proc.returncode:raise RuntimeError('Body 采集失败，请检查 body.log')
            finally:
                finish.set()
                if proc.poll() is None:
                    (p/'stop').touch()
                    proc.wait()
                if reader.ident is not None:reader.join(timeout=1)
    finally:
        note('恢复两块板的原程序')
        hw.rom(p,False)
        hw.ready(p,'after.log')
    log=(p/'body.log').read_bytes()
    result=re.search(rb'BODY_STREAM blocks=(\d+) late=(\d+) state=444f4e45',log)
    if b'BODY_RESTORED=1' not in log or not result or not seq:raise RuntimeError('未确认完整采集和恢复')
    note(f'Head {seq} 包，Body {int(result[1])} 块，位时钟迟到 {int(result[2])} 次')
    return p

if __name__=='__main__':
    run()
