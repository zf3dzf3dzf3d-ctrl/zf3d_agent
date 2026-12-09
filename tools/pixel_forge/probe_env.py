# -*- coding: utf-8 -*-
"""bravo·FLUX 线·侦察脚本：磁盘余量 + python/pip 版本 + 已装包检测（只读，无网络）"""
import os
import shutil
import sys

print("== disks ==")
for d in ("C:\\", "D:\\", "E:\\"):
    if os.path.exists(d):
        t = shutil.disk_usage(d)
        print(d, "free=%.1fGB" % (n_free := t.free / 2**30), "total=%.1fGB" % (t.total / 2**30))

print("== python ==")
print(sys.version.split()[0], sys.executable)

print("== pip ==")
try:
    import pip
    print("pip", pip.__version__)
except Exception as e:
    print("pip import fail:", e)

print("== pkgs ==")
for name in ("torch", "diffusers", "transformers", "forge", "accelerate", "safetensors", "rembg", "numpy", "scipy"):
    try:
        m = __import__(name)
        print(name, getattr(m, "__version__", "?"))
    except Exception:
        print(name, "NOT INSTALLED")
