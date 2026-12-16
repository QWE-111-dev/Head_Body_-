"""只读复算 2026-12-15 交接包的两轮数字时钟证据。无需连板或安装依赖。"""

import argparse
from bisect import bisect_left
import json
from statistics import mean, median, quantiles
from zipfile import ZipFile


def read_record(archive, name):
    entry = archive.getinfo(f"evidence/clock-sync/{name}.json")
    if entry.file_size > 1_000_000:
        raise ValueError(f"{name} 超出本次台架记录大小范围")
    return json.loads(archive.read(entry))


def elapsed(ticks, origin, expected_step):
    # 分别展开两条计数序列，起点均相对本轮首个 Head 边沿。
    first = (ticks[0] - origin) % (1 << 32)
    if first >= 1 << 31:
        raise ValueError("起点不在本轮时钟窗口内")
    result = [first]
    for previous, current in zip(ticks, ticks[1:]):
        delta = (current - previous) % (1 << 32)
        if not 0.8 * expected_step < delta < 1.2 * expected_step:
            raise ValueError("边沿间隔异常，检查丢标记、重复、重启或时钟变化")
        result.append(result[-1] + delta)
    return result


def review(cal, record):
    hz = record["timer_hz"]
    if hz != cal["timer_hz"] or hz != 80_000_000 or record["frame_prescale"] != 120:
        raise ValueError("计时或分频配置与本次台架不符")
    if cal["lost"] or record["head_lost"] or record["body_lost"]:
        raise ValueError("采集溢出")
    raw, head, body = cal["ticks"], record["head_timestamps"], record["body_timestamps"]
    if len(raw) < 800 or len(head) < 2 or len(body) != 500:
        raise ValueError("原始校准或 500 个 Body 标记不完整")
    raw = elapsed(raw, raw[0], hz / 24000)
    origin = head[0]
    head = elapsed(head, origin, hz * 238 / 24000)
    body = elapsed(body, origin, hz * 240 / 12000)
    if body[-1] > head[-1]:
        raise ValueError("标记超出 Head 覆盖范围")
    step = median(b - a for a, b in zip(head, head[1:]))
    ratio = step / (raw[-1] / (len(raw) - 1))
    if abs(ratio - 238) > 0.1:
        raise ValueError("实测分频偏离 238 帧，须重新标定")
    frames = []
    for tick in body:
        i = max(1, bisect_left(head, tick))
        fraction = (tick - head[i - 1]) / (head[i] - head[i - 1])
        frames.append((i - 1 + fraction) * round(ratio))
    us_per_frame = step * 1e6 / (hz * round(ratio))
    drift = (frames[-1] - frames[0] - (len(body) - 1) * 480) * us_per_frame
    errors = []
    for i in range(5, len(frames)):
        # 对等间隔的五个样本序号做最小二乘直线拟合，外推第六个标记。
        previous = frames[i - 5:i]
        slope = sum(x * y for x, y in zip(range(-2, 3), previous)) / 10
        errors.append(abs(frames[i] - (mean(previous) + 3 * slope)) * us_per_frame)
    # Body 保留 120000 点中的末 8000 点。仅取落在窗口内的完整标记。
    first_retained_marker = (120_000 - 8_000 + 239) // 240
    return {
        "markers": len(body),
        "predictions": len(errors),
        "frames_per_edge": round(ratio),
        "interval_s": round((body[-1] - body[0]) / hz, 6),
        "drift_ms": round(drift / 1000, 3),
        "p95_us": round(quantiles(errors, n=100, method="inclusive")[94], 3),
        "max_us": round(max(errors), 3),
        "tail_anchor_span_s": round((body[-1] - body[first_retained_marker]) / hz, 6),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", help="Head_Body 四麦交接 ZIP 路径")
    with ZipFile(parser.parse_args().archive) as package:
        calibration = read_record(package, "head-raw-frames")
        for trial in ("capture-1", "capture-2"):
            print(trial, json.dumps(review(calibration, read_record(package, trial))))
