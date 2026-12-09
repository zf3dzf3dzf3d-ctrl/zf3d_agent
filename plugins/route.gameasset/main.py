# -*- coding: utf-8 -*-
"""route.gameasset：i游戏素材域路由（素材库/本地生成/云端收编/ComfyUI 探测）。

素材库真源 private/gameassets/（HTTP 不可直读），图片经 /api/gameasset/file 代理读
（normpath 越权 403，照 mixin_idol 模式）。本地生成走后台线程 + tmp/iasset_venv
子进程（sd-turbo 模型已在盘 tmp/models/sd-turbo，torch 不进主服务进程）；
云端生成复用 domain_igen 桥：前端直调 /api/igen/generate + /api/igen/status，
产物经 POST /api/gameasset/save 收编入库（仅接受本机 /api/igen/image 前缀）。
本地生成任务表为进程内存（服务重启即清，属可接受语义：草稿轨）。
"""
import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request

_BASE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
_ASSET_ROOT = os.path.normpath(os.path.join(_BASE, 'private', 'gameassets'))
_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'scripts', 'gen_one.py')
_VENV_PY = os.path.normpath(os.path.join(_BASE, 'tmp', 'iasset_venv', 'Scripts', 'python.exe'))
_COMFY = 'http://127.0.0.1:8188'
_SELF = 'http://127.0.0.1:8630'

_IMG_EXT = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'}
_CTYPE = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
          '.webp': 'image/webp', '.gif': 'image/gif', '.bmp': 'image/bmp'}

_jobs = {}
_jobs_lock = threading.Lock()
_gen_lock = threading.Lock()   # 本地生图串行：sd-turbo 显存/内存约束，一次只跑一个


def _ga_get(handler):
    parsed = urllib.parse.urlparse(handler.path)
    qs = urllib.parse.parse_qs(parsed.query)
    path = parsed.path
    try:
        if path == '/api/gameasset/list':
            items = []
            if os.path.isdir(_ASSET_ROOT):
                for dirpath, _dirs, files in os.walk(_ASSET_ROOT):
                    for fn in files:
                        ext = os.path.splitext(fn)[1].lower()
                        if ext not in _IMG_EXT:
                            continue
                        full = os.path.join(dirpath, fn)
                        rel = os.path.relpath(full, _ASSET_ROOT).replace('\\', '/')
                        if rel.split('/')[0].startswith('.'):
                            continue
                        try:
                            st = os.stat(full)
                        except OSError:
                            continue
                        meta = {}
                        sidecar = os.path.splitext(full)[0] + '.json'
                        if os.path.isfile(sidecar):
                            try:
                                with open(sidecar, 'r', encoding='utf-8') as f:
                                    meta = json.load(f)
                            except Exception:
                                meta = {}
                        items.append({'file': rel, 'name': fn, 'size': st.st_size,
                                      'mtime': int(st.st_mtime * 1000),
                                      'prompt': str(meta.get('prompt') or ''),
                                      'track': str(meta.get('track') or ''),
                                      'seed': meta.get('seed')})
            items.sort(key=lambda x: x['mtime'], reverse=True)
            return handler._send_json({'ok': True, 'items': items[:500], 'total': len(items)})

        if path == '/api/gameasset/file':
            rel = (qs.get('rel') or [''])[0]
            if not rel:
                return handler._send_json({'ok': False, 'err': 'rel required'}, 400)
            full = os.path.normpath(os.path.join(_ASSET_ROOT, rel))
            if full != _ASSET_ROOT and not full.startswith(_ASSET_ROOT + os.sep):
                return handler._send_json({'ok': False, 'err': 'forbidden'}, 403)
            ext = os.path.splitext(full)[1].lower()
            if ext not in _IMG_EXT or not os.path.isfile(full):
                return handler._send_json({'ok': False, 'err': 'not found'}, 404)
            with open(full, 'rb') as f:
                blob = f.read()
            handler.send_response(200)
            handler.send_header('Content-Type', _CTYPE.get(ext, 'application/octet-stream'))
            handler.send_header('Content-Length', str(len(blob)))
            handler.send_header('Cache-Control', 'private, max-age=300')
            handler.end_headers()
            handler.wfile.write(blob)
            return None

        if path == '/api/gameasset/status':
            job = (qs.get('job') or [''])[0]
            with _jobs_lock:
                st = _jobs.get(job)
                if st is None:
                    return handler._send_json({'ok': False, 'err': 'no such job'}, 404)
                return handler._send_json({'ok': True, 'job': job, **dict(st)})

        if path == '/api/gameasset/comfy':
            running = False
            try:
                with urllib.request.urlopen(_COMFY + '/', timeout=1.5) as r:
                    running = (r.status == 200)
            except Exception:
                running = False
            return handler._send_json({'ok': True, 'running': running, 'url': _COMFY})

        return handler._send_json({'ok': False, 'err': 'unknown path'}, 404)
    except Exception as e:
        try:
            return handler._send_json({'ok': False, 'err': str(e)[:300]}, 500)
        except Exception:
            return None


def _run_local_job(job_id, prompt, seed, steps, width, height, negative):
    outdir = os.path.join(_ASSET_ROOT, 'local')
    os.makedirs(outdir, exist_ok=True)
    cmd = [_VENV_PY, _SCRIPT, '--prompt', prompt,
           '--outdir', outdir, '--name', job_id,
           '--steps', str(steps), '--width', str(width), '--height', str(height)]
    if seed > 0:
        cmd += ['--seed', str(seed)]
    if negative:
        cmd += ['--negative', negative]
    t0 = time.time()
    try:
        with _gen_lock:   # 串行：排队等上一个生成完
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or ('runner exit %s' % proc.returncode))[-400:])
        with _jobs_lock:
            _jobs[job_id] = {'status': 'done', 'track': 'local',
                             'file': 'local/%s.png' % job_id,
                             'seconds': round(time.time() - t0, 1)}
    except Exception as e:
        with _jobs_lock:
            _jobs[job_id] = {'status': 'error', 'track': 'local', 'err': str(e)[:400]}


def _ga_post(handler):
    try:
        body = handler._read_json()
    except Exception:
        body = None
    if not isinstance(body, dict):
        return handler._send_json({'ok': False, 'err': 'bad body'}, 400)
    try:
        action = str(body.get('action') or 'generate')

        if action == 'generate':
            track = str(body.get('track') or 'local')
            prompt = str(body.get('prompt') or '').strip()
            if not prompt:
                return handler._send_json({'ok': False, 'err': 'prompt required'}, 400)
            job_id = 'ga%d' % int(time.time() * 1000)
            if track == 'local':
                if not os.path.isfile(_VENV_PY):
                    return handler._send_json({'ok': False, 'err': '本地生图环境缺失（tmp/iasset_venv），请改用云端轨'}, 503)
                if not os.path.isfile(_SCRIPT):
                    return handler._send_json({'ok': False, 'err': '生成脚本缺失（scripts/gen_one.py）'}, 503)
                try:
                    seed = int(body.get('seed') or 0)
                except (TypeError, ValueError):
                    seed = 0
                if seed < 0:
                    seed = 0   # 0 = 随机种子
                try:
                    steps = max(1, min(8, int(body.get('steps') or 4)))
                except (TypeError, ValueError):
                    steps = 4
                try:
                    width = max(256, min(768, int(body.get('width') or 512)))
                except (TypeError, ValueError):
                    width = 512
                try:
                    height = max(256, min(768, int(body.get('height') or 512)))
                except (TypeError, ValueError):
                    height = 512
                negative = str(body.get('negative') or '')[:300]
                with _jobs_lock:
                    _jobs[job_id] = {'status': 'running', 'track': 'local'}
                threading.Thread(target=_run_local_job,
                                 args=(job_id, prompt[:600], seed, steps, width, height, negative),
                                 daemon=True).start()
                return handler._send_json({'ok': True, 'job': job_id, 'track': 'local'})
            return handler._send_json({'ok': False, 'err': 'unknown track（云端轨由前端直调 /api/igen，产物走 /save 收编）'}, 400)

        if action == 'save':
            # 云端轨收编：url 只允许本机 /api/igen/image 前缀（防 SSRF）
            url = str(body.get('url') or '')
            if not url.startswith('/api/igen/image?rel='):
                return handler._send_json({'ok': False, 'err': 'only /api/igen/image?rel= allowed'}, 400)
            with urllib.request.urlopen(_SELF + url, timeout=30) as r:
                blob = r.read(20 * 1024 * 1024)
            if not (blob[:8] == b'\x89PNG\r\n\x1a\n' or blob[:3] == b'\xff\xd8\xff' or blob[:4] == b'RIFF'):
                return handler._send_json({'ok': False, 'err': 'not an image'}, 400)
            sub = 'cloud'
            cdir = os.path.join(_ASSET_ROOT, sub)
            os.makedirs(cdir, exist_ok=True)
            name = 'ig%d.png' % int(time.time() * 1000)
            full = os.path.join(cdir, name)
            with open(full, 'wb') as f:
                f.write(blob)
            meta = {'prompt': str(body.get('prompt') or '')[:600], 'track': 'cloud',
                    'model': str(body.get('model') or ''), 'ts': int(time.time() * 1000)}
            with open(os.path.splitext(full)[0] + '.json', 'w', encoding='utf-8') as f:
                json.dump(meta, f, ensure_ascii=False, indent=2)
            return handler._send_json({'ok': True, 'file': '%s/%s' % (sub, name)})

        return handler._send_json({'ok': False, 'err': 'bad action'}, 400)
    except Exception as e:
        return handler._send_json({'ok': False, 'err': str(e)[:300]}, 500)


def setup(ctx):
    ctx.route.get(('/api/gameasset/list', '/api/gameasset/file',
                   '/api/gameasset/status', '/api/gameasset/comfy'))(lambda h, p, q: _ga_get(h))
    ctx.route.post('/api/gameasset/generate')(lambda h, p, q: _ga_post(h))
    ctx.route.post('/api/gameasset/save')(lambda h, p, q: _ga_post(h))
    ctx.log.info('route.gameasset: 4 GET + 2 POST registered（素材库 private/gameassets）')


def teardown(ctx):
    ctx.log.info('route.gameasset teardown')
