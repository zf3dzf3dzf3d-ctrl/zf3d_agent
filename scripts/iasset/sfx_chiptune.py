# -*- coding: utf-8 -*-
"""
sfx_chiptune.py - 8-bit 芯片音效合成器（复刻 meowa 音效线；纯标准库，零模型零依赖）

波形：square(方波)/triangle(三角)/noise(噪声)，支持扫频(sweep)与指数衰减(hit)
配方：meowa 常见 UI/游戏音效的等效复刻
  coin    双音上行(马里金币)
  jump    快速上扫方波
  laser   高→低下扫
  hit     噪声爆+快衰减
  powerup 四连琶音上行
  blip    短滴(菜单确认)
输出：22050Hz 单声道 16bit WAV
"""
import array
import math
import os
import random
import struct
import wave

SR = 22050


def _fade(samples, ms_in=4, ms_out=10):
    """首尾淡入淡出防爆音"""
    n = len(samples)
    fi = max(1, int(SR * ms_in / 1000))
    fo = max(1, int(SR * ms_out / 1000))
    for i in range(min(fi, n)):
        samples[i] *= i / fi
    for i in range(min(fo, n)):
        samples[n - 1 - i] *= i / fo
    return samples


def _tone(kind, freq, dur, duty=0.5, decay=None):
    """合成一段波形。freq 可为数字或 (f0, f1) 扫频；decay=指数衰减系数(仅噪声/方波用)"""
    n = int(SR * dur)
    out = []
    ph = 0.0
    rnd = random.Random(1234)
    f0, f1 = (freq, freq) if isinstance(freq, (int, float)) else (freq[0], freq[1])
    for i in range(n):
        t = i / SR
        f = f0 + (f1 - f0) * (t / dur)
        ph = (ph + f / SR) % 1.0
        if kind == 'square':
            v = 1.0 if ph < duty else -1.0
        elif kind == 'triangle':
            v = 4 * ph - 1 if ph < 0.5 else 3 - 4 * ph
        elif kind == 'noise':
            v = rnd.uniform(-1, 1)
        else:
            raise ValueError('未知波形: %s' % kind)
        env = math.exp(-decay * t) if decay else 1.0
        out.append(v * env * 0.8)
    return _fade(out)


RECIPES = {
    'coin':    [('square', 988, 0.08), ('square', 1319, 0.22)],
    'jump':    [('square', (150, 600), 0.25)],
    'laser':   [('square', (900, 120), 0.18)],
    'hit':     [('noise', 0, 0.15, 18)],
    'powerup': [('square', 523, 0.09), ('square', 659, 0.09),
                ('square', 784, 0.09), ('square', 1047, 0.18)],
    'blip':    [('square', 880, 0.06)],
}


def render(kind, out):
    """按配方合成音效写 WAV，返回输出路径"""
    if kind not in RECIPES:
        raise ValueError('未知配方 %s，可选: %s' % (kind, ', '.join(sorted(RECIPES))))
    samples = []
    for seg in RECIPES[kind]:
        k, f, dur = seg[0], seg[1], seg[2]
        decay = seg[3] if len(seg) > 3 else None
        duty = 0.5
        samples.extend(_tone(k, f, dur, duty=duty, decay=decay))
    pcm = array.array('h', (int(max(-1.0, min(1.0, s)) * 32767) for s in samples))
    d = os.path.dirname(os.path.abspath(out))
    os.makedirs(d, exist_ok=True)
    with wave.open(out, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes() if hasattr(pcm, 'tobytes') else pcm.tostring())
    return out


if __name__ == '__main__':
    import sys as _s
    if len(a_ := _s.argv) >= 3:
        print('OK', render(a_[1], a_[2]))
    else:
        print('用法: python sfx_chiptune.py <coin|jump|laser|hit|powerup|blip> <out.wav>')
