# -*- coding: utf-8 -*-
"""环境依赖探测：pixel-forge 复刻管线所需库"""
import importlib.util

def ver(mod):
    try:
        m = __import__(mod)
        return getattr(m, '__version__', 'ok')
    except Exception as e:
        return 'MISSING(%s)' % type(e).__name__

for m in ['PIL', 'numpy', 'rembg', 'cv2', 'scipy', 'onnxruntime']:
    print(m, '=', ver(m))
