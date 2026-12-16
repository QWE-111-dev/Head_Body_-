from pathlib import Path
from datetime import datetime
import subprocess, time, shutil, zlib, re, hashlib
import serial
from serial.tools.list_ports import comports

ROOT=Path(__file__).resolve().parent
ESP=Path('D:/esp-idf/Espressif')
PY=ESP/'python_env/idf5.5_py3.11_env/Scripts/python.exe'
OC=ESP/'tools/openocd-esp32/v0.12.0-esp32-20251215/openocd-esp32'
MAC='28:84:85:5d:86:98'
BIN=ROOT/'ram/build/head_body_clock_probe.bin'
BODY=ROOT/'body-mic-ram'

def port():
    for _ in range(30):
        for p in comports():
            if (p.vid,p.pid)==(0x303a,0x1001) and (p.serial_number or '').lower()==MAC:
                return p.device
        time.sleep(.2)
    raise RuntimeError('未发现指定 Head，请检查 USB 连接')

def rom(folder,load,image=BIN):
    args=['--after','no_reset','load_ram',str(image)] if load else ['--after','hard_reset','read_mac']
    run=subprocess.run([PY,'-m','esptool','--chip','esp32s3','--port',port(),'--baud','460800',
        '--before','usb_reset','--no-stub',*args],capture_output=True,timeout=25)
    log=run.stdout+run.stderr
    (folder/('load.log' if load else 'return.log')).write_bytes(log)
    if run.returncode or MAC.encode() not in log.lower():
        raise RuntimeError(log.decode(errors='replace')[-650:])

def body(folder):
    for name,src,digest in [
        ('probe.elf','prebuilt/body_sync_probe.ram.elf','5a9fbd72f41a819c546f50a955ab884745093e31295d493cf970a4c03b127c3a'),
        ('run.tcl','run-sync.tcl','c60a26a1045a270e8e9ef348f7eabad3c543a964331d5413bbf535e0068d819e'),
        ('body.cfg','body-v1-swd.cfg','9dcfd3029e1ec28bdb5736b2be4131ba9112e962a7da184ecddcbc095844abc6')]:
        data=(BODY/src).read_bytes()
        if hashlib.sha256(data).hexdigest()!=digest: raise ValueError(src)
        (folder/name).write_bytes(data)
    run=subprocess.run([OC/'bin/openocd.exe','-s',OC/'share/openocd/scripts','-f','body.cfg','-f','run.tcl'],
        cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    log=run.stdout
    (folder/'body.log').write_bytes(log)
    if run.returncode or b'BODY_RESTORED=1' not in log or not re.search(rb'samples=8000 .* markers=500 ',log):
        raise RuntimeError('Body 复核失败，请查看 body.log\n'+log.decode(errors='replace')[-480:])

def ready(folder,name):
    deadline=time.monotonic()+9
    data=bytearray()
    with serial.Serial(port(),115200,timeout=.12,write_timeout=1) as s:
        while time.monotonic()<deadline:
            s.write(b'STATUS\n')
            data.extend(s.read(8192))
            if b'HEAD_V2 CMD_DONE STATUS' in data and b'HEAD_V2 STATUS sleep=0' in data:
                (folder/name).write_bytes(data)
                return
            time.sleep(.25)
    (folder/name).write_bytes(data)
    raise RuntimeError('Head 原音频程序未就绪，请检查 '+name)

def capture(note=print):
    folder=ROOT/'runs'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    folder.mkdir(parents=True)
    note(str(folder))
    if not BIN.exists(): raise RuntimeError('请先编译 Head RAM 程序')
    ready(folder,'before.log')
    try:
        rom(folder,True)
        time.sleep(.9)
        with serial.Serial(port(),115200,timeout=3,write_timeout=1) as s:
            s.reset_input_buffer()
            s.write(b'?')
            if b'CLOCK_READY' not in s.read_until(b'CLOCK_READY'): raise RuntimeError('Head 无应答')
            s.write(b'a')
            if b'CLOCK_ARMED' not in s.read_until(b'CLOCK_ARMED'): raise RuntimeError('Head 未启动')
            note('正在采样，请在第 9 至 13 秒持续发出声音')
            body(folder)
            s.write(b'd')
            buf=bytearray()
            for _ in range(5000):
                line=s.readline()
                if not line: break
                buf.extend(line)
                if line.startswith(b'CLOCK_END'): break
            (folder/'marks.txt').write_bytes(buf)
            line=s.readline()
            (folder/'header.txt').write_bytes(line)
            if not line.startswith(b'DATA '):
                raise RuntimeError('未收齐同步标记，请检查 Body PA2 到 Head GPIO5 的连线。'+str(buf[:85]))
            _,blocks,errors,size,crc=line.split()
            if int(size)!=26*512*6: raise ValueError(line)
            raw=s.read(int(size))
            (folder/'head.bin').write_bytes(raw)
            if int(errors) or zlib.crc32(raw)!=int(crc): raise ValueError((line,len(raw),zlib.crc32(raw)))
    finally:
        note('正在恢复 Head')
        rom(folder,False)
        ready(folder,'after.log')
    return folder

if __name__=='__main__':
    print(capture())
