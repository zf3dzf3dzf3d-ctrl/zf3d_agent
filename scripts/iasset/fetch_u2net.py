# -*- coding: utf-8 -*-
"""u2net.onnx 下载器 v5：修复 v4 控制流 bug（尺寸达标立即裁决，禁止误重开）"""
import os, sys
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
OUT = os.path.join(ROOT, 'private', 'models', 'rembg', 'u2net.onnx')
EXPECT_MIN = 160 * 1024 * 1024
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
sys.path.insert(0, os.path.join(ROOT, 'python', 'pylibs_rembg'))

def http(url, headers=None, timeout=45):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    return urllib.request.urlopen(req, timeout=timeout)

def probe_size(url):
    try:
        with http(url, {'Range': 'bytes=0-0'}, 20) as r:
            cr = r.headers.get('Content-Range', '')
            if '/' in cr:
                return int(cr.rsplit('/', 1)[1])
    except Exception:
        pass
    return None

def model_loads():
    """唯一裁决：onnxruntime 真实加载"""
    try:
        import onnxruntime as ort
        sess = ort.InferenceSession(OUT, providers=['CPUExecutionProvider'])
        _ = sess.get_inputs()[0].name
        return True
    except Exception as e:
        print('  加载裁决失败:', type(e).__name__, str(e)[:80])
        return False

def fsize():
    return os.path.getsize(OUT) if os.path.exists(OUT) else 0

def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    # 快路径：已有文件
    if fsize() >= EXPECT_MIN:
        if model_loads():
            print('RESULT: PASS(已有有效模型 %.1fMB)' % (fsize() / 1048576))
            return 0
        print('满尺寸但内容无效，删除')
        os.remove(OUT)
    elif fsize() > 0:
        print('残段 %.1fMB，续传' % (fsize() / 1048576))

    sources = [
        ('hf:Gulraiz00/u2net', 'https://hf-mirror.com/Gulraiz00/u2net/resolve/main/u2net.onnx'),
        ('github直连', 'https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net.onnx'),
    ]
    for tag, url in sources:
        expected = probe_size(url)
        if not expected or expected < EXPECT_MIN:
            print('[%s] 探测失败(%s)，跳过' % (tag, expected))
            continue
        print('[%s] 远端 %.1f MB' % (tag, expected / 1048576))
        for attempt in range(1, 41):
            have = fsize()
            if have >= expected:
                break  # 尺寸达标 -> 只走裁决，绝不重开
            try:
                headers = {'Range': 'bytes=%d-' % have} if have else {}
                with http(url, headers, 60) as r:
                    if have and r.getcode() != 206:
                        # 单源不支持续传 -> 只能重开（同源一致性仍保证）
                        os.remove(OUT)
                        have = 0
                        headers = {}
                    with open(OUT, 'ab' if have else 'wb') as f:
                        while True:
                            chunk = r.read(1024 * 256)
                            if not chunk:
                                break
                            f.write(chunk)
                now = fsize()
                print('  #%d %.1f/%.1f MB%s' % (attempt, now / 1048576, expected / 1048576,
                      ' [完整]' if now >= expected else ''), flush=True)
            except Exception as e:
                print('  #%d 中断: %s (已存 %.1fMB)' % (attempt, type(e).__name__, fsize() / 1048576), flush=True)
                if fsize() == 0 and not os.path.exists(OUT):
                    open(OUT, 'wb').close()
        if fsize() >= expected and model_loads():
            print('RESULT: PASS %.1fMB @ %s' % (fsize() / 1048576, tag))
            return 0
        # 内容裁决失败才允许换源/重下
        if fsize() > 0:
            os.remove(OUT)
    print('RESULT: FAIL')
    return 1

if __name__ == '__main__':
    sys.exit(main())
