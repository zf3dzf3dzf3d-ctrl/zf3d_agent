# -*- coding: utf-8 -*-
"""bravo·FLUX线·断点续传下载器：Range分块+无限重试，对抗SSL间歇断裂（可跨调用续传）"""
import os
import time
import urllib.request


def _egress_gated_urlopen(req, timeout):
    """【fix3#P0-11-06 2026-12-04 bravo】出域闸：kill_switch/策略/敏感扫描，命中抛 URLError。
    【fix4 F-02 2026-12-05】闸 import 失败同样 fail-closed（对齐 server 侧 _shared.py v52 口径：宁可断网不可静默放行）；
    闸 check 异常 fail-closed。"""
    import urllib.request as _uq
    import urllib.error as _ue
    try:
        from egress_gate import check as _egc
    except Exception as _gate_err:
        raise _ue.URLError('egress blocked: gate unavailable (fail-closed): %s' % _gate_err)
    try:
        _eg = _egc('tool', 'outbound', getattr(req, 'full_url', ''), actor='fetch_torch')
        if _eg.get('decision') == 'block':
            raise _ue.URLError('egress blocked: kill_switch on / policy deny / sensitive scan')
    except _ue.URLError:
        raise
    except Exception:
        raise _ue.URLError('egress blocked: gate check failed (fail-closed)')
    return _uq.urlopen(req, timeout=timeout)

URL = "https://download.pytorch.org/whl/cu121/torch-2.5.1%2Bcu121-cp311-cp311-win_amd64.whl"
DST = r"D:\zf_models\wheels\torch-2.5.1+cu121-cp311-cp311-win_amd64.whl"
CHUNK = 8 * 2**20  # 8MB
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

os.makedirs(os.path.dirname(DST), exist_ok=True)

# HEAD 拿精确大小
req = urllib.request.Request(URL, method="HEAD", headers=UA)
with _egress_gated_urlopen(req, timeout=30) as r:
    total = int(r.headers["Content-Length"])
print("total: %d bytes = %.2fGB" % (total, total / 2**30), flush=True)

offset = os.path.getsize(DST) if os.path.exists(DST) else 0
print("resume from: %.2fGB" % (offset / 2**30), flush=True)
t0 = time.time()
errs = 0
while offset < total:
    try:
        req = urllib.request.Request(URL, headers=dict(UA, **{"Range": "bytes=%d-" % offset}))
        with _egress_gated_urlopen(req, timeout=60) as r:
            with open(DST, "ab") as f:
                while True:
                    buf = r.read(CHUNK)
                    if not buf:
                        break
                    f.write(buf)
                    offset += len(buf)
    except Exception as e:
        errs += 1
        print("retry#%d @%.2fGB: %s" % (errs, offset / 2**30, str(e)[:80]), flush=True)
        time.sleep(2)
        offset = os.path.getsize(DST) if os.path.exists(DST) else 0
    print("progress %.2f/%.2fGB  avg %.2fMB/s" % (offset / 2**30, total / 2**30, offset / max(time.time() - t0, 1) / 2**20), flush=True)

print("DONE" if offset >= total else "INCOMPLETE")
