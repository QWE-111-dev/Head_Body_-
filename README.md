# Head + Body 四麦声源定位

Head 三麦与 Body 圆麦同步采集。Windows 上可以先离线验证算法、打开两个界面。**开始采集需要已装配和配置好的双板设备**。仓库附两套 Head RAM 镜像及对应 Body ELF，常规运行无需自行编译。

## 1. 配置 Python 并离线自检

安装 Git 和 Windows x64 版 Python 3.14，安装时包含 pip、Tcl/Tk，并将 python 加入 PATH。以下命令在 PowerShell 中执行，实测 Python 3.14.10。已有仓库可直接在仓库根目录从创建环境开始。

```powershell
git clone https://github.com/QWE-111-dev/Head_Body_-.git
cd Head_Body_-
python -V
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install numpy==2.5.5 scipy==1.18.1 pyserial==3.5
.\.venv\Scripts\python.exe -m unittest discover
```

预期 17 项测试通过，末尾显示 OK。以下命令任选一条，无需激活环境。缺少 tkinter 时用 Python 安装器补装 Tcl/Tk。仓库里的 live.cmd 和 start.cmd 依赖原工作区的 simulation 虚拟环境，独立克隆请用下面的命令。

```powershell
# 实时定位
.\.venv\Scripts\python.exe live_panel.py

# 同步短录
.\.venv\Scripts\python.exe panel.py
```

无设备时只检查窗口能否打开。完成下一节后再点击采集。请勿同时运行两个采集任务。

## 2. 准备实机

1. 固定设备，确保电机恢复使能时周围安全。Head ESP32-S3 用原生 USB 数据线连接，Body V1.0 GD32F103CBT6 通过 ST-Link/SWD 连接，安装对应驱动。关闭串口监视器和其他调试器。采集会暂停 Body 原程序并临时加载 RAM 探针，等待恢复完成后再断开。
2. Head 须已运行兼容的常驻音频程序，能响应 STATUS 并返回 `HEAD_V2 CMD_DONE STATUS` 和 `HEAD_V2 STATUS sleep=0`。本仓库未附该常驻程序。空白板需先向维护者取得匹配的基础固件和接线说明。不要把 RAM 镜像烧入 Flash。
3. 安装 ESP-IDF 5.5.3 的 Windows 工具环境，包含 esptool 和支持 ST-Link 的 OpenOCD。打开 [capture.py](capture.py)，按本机修改顶部常量。PY 指向 ESP-IDF 自带的 Python，OC 指向包含 bin/openocd.exe 与 share/openocd/scripts 的目录。默认 ESP 根目录为 D:/esp-idf/Espressif，默认工具环境为 idf5.5_py3.11_env 和 v0.12.0-esp32-20251215。这里的 Python 与界面虚拟环境分开。
4. 在项目根目录运行以下检查。确认两个路径均为 True，找到 VID:PID 为 303A:1001 的 Head，把其 USB 序列号按小写冒号格式填入 capture.py 的 MAC。默认只识别原板。更改后重启界面。

```powershell
.\.venv\Scripts\python.exe -m serial.tools.list_ports -v
.\.venv\Scripts\python.exe -c "import capture as c; print(c.PY.is_file(), (c.OC/'bin/openocd.exe').is_file())"
```

## 3. 第一次采集

- 实时窗口默认近场 30 厘米。点开始后先安静 3 秒，再发声。橙色表示估计不确定，灰色为上次估计。该模式不测距，适用范围见[实时验证](实时验证.md)。
- 短录先点“四麦检查”，按倒计时播放固定位置的宽带声，再点“测一次方向”。更换板子或移动麦克风后，按[使用说明](使用说明.md)重测坐标和校准。
- 数据与日志在 runs 下按时间分目录保存。历史原始录音未附，依赖旧录音的复算不能直接复现。另见[验证记录](验证记录.md)和[架构审查](四麦架构审查.md)。

## 固件与故障排查

- 两个 Head 镜像同名，短录用 ram/build/head_body_clock_probe.bin，实时用 stream-head/build/head_body_clock_probe.bin。需要研究源码时，可在单独副本的 ESP-IDF PowerShell 中分别运行 `idf.py -C ram build` 和 `idf.py -C stream-head build`，目标为 ESP32-S3。重编译可能改变哈希，实时程序只接受指定镜像。
- Body 实时版有 stream-body.c 和 stream-body.elf，短录版只附 body-mic-ram/prebuilt/body_sync_probe.ram.elf。仓库尚不能从源码重建全部固件。
- 遇到文件校验失败，先用 Git 全新克隆并保留 .gitattributes。body-v1-swd.cfg 必须为 LF，两份 Tcl 必须为 CRLF。不要跳过哈希校验。若提示 Head 未就绪，检查常驻程序、睡眠状态及本轮 before.log。
