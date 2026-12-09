#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""video_analyze — 视频理解引擎（M4 0→1，第11组 alpha 2026-12-06）

流水线：抽关键帧(≤8) → faster-whisper 本地 ASR（可选）→ 多模态视觉汇总 → 结构化结果。
设计对标：Gemini/Veo 的 video understanding 思路——关键帧+转写双通道喂给视觉 LLM，零视频原生模型依赖。

安全边界：
- 本地路径仅限项目根内（含 private/），外部路径拒绝并提示改用 URL 或拷入项目；
- URL 仅 https，走 util_net_guard.guard_fetch（出域闸+SSRF 拦截）+ 256MB 上限 + video/* 校验；
- 抽帧/音频中间产物只落 tmp/video_analyze/（自动清理保留最近 20 个作业目录）；
- ffmpeg 单源解析（ffmpeg_path.resolve + PATH + 常见位置），无 ffmpeg 时报错不装不猜；
- ASR 失败不阻塞视觉通道（降级语义，对齐系统「降级可用」纪律）。

用法（AI 工具 ivideo_analyze / HTTP POST /api/ivideo/analyze 均走此引擎）：
    analyze_video(source, question=..., max_frames=8, with_asr=True)
CLI 自跑：python server/video/video_analyze.py <视频路径|https URL> [问题]
"""

import base64
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))  # 项目根
SERVER_DIR = os.path.join(BASE_DIR, 'server')
TMP_ROOT = os.path.join(BASE_DIR, 'tmp', 'video_analyze')
_KEEP_JOBS = 20                      # 保留最近 N 个作业目录
_URL_MAX_BYTES = 256 * 1024 * 1024   # 远程视频下载上限 256MB
_ASR_MAX_SEC = 600                   # ASR 只转写前 10 分钟（长视频防跑飞）
_FRAME_TIMEOUT = 60                  # ffmpeg 抽帧单命令超时
_ASR_TIMEOUT = 300                   # ASR 总超时
_VISION_TIMEOUT = 180                # 视觉汇总超时
_t0_guard = 0.0                      # ASR 粗粒度限时锚点（analyze_video 里刷新）


# ---------------------------------------------------------------- ffmpeg 单源
def resolve_ffmpeg():
    """跨平台 ffmpeg 定位：PATH → ffmpeg_path 单源（server/）→ 常见位置（对齐 mixin_media 候选链）。"""
    cands = [shutil.which('ffmpeg')]
    try:
        if SERVER_DIR not in sys.path:
            sys.path.insert(0, SERVER_DIR)
        from ffmpeg_path import resolve as _ffp
        cands.append(_ffp())
    except (ImportError, OSError):
        pass
    cands += ['/usr/local/bin/ffmpeg', '/opt/homebrew/bin/ffmpeg', '/usr/bin/ffmpeg']
    return next((p for p in cands if p and os.path.exists(p)), None)


def _ffprobe_duration(ffmpeg, video_path):
    """ffprobe 拿时长；没有 ffprobe 则解析 ffmpeg -i stderr 兜底；再不行 None。"""
    fp = None
    if ffmpeg:
        cand = os.path.join(os.path.dirname(ffmpeg),
                            'ffprobe' + ('.exe' if os.name == 'nt' else ''))
        if os.path.exists(cand):
            fp = cand
    if fp:
        try:
            out = subprocess.run(
                [fp, '-v', 'quiet', '-print_format', 'json', '-show_format', video_path],
                capture_output=True, timeout=15,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
            ).stdout.decode('utf-8', 'replace')
            return float(json.loads(out).get('format', {}).get('duration') or 0) or None
        except Exception:
            pass
    if ffmpeg:
        try:
            err = subprocess.run([ffmpeg, '-i', video_path], capture_output=True,
                                 timeout=15,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
                                 ).stderr.decode('utf-8', 'replace')
            m = re.search(r'Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)', err)
            if m:
                h, mi, s = m.groups()
                return int(h) * 3600 + int(mi) * 60 + float(s)
        except Exception:
            pass
    return None


# ---------------------------------------------------------------- 抽帧
def extract_frames(video_path, out_dir, max_frames=8):
    """关键帧抽取：场景检测优先（gt(scene,0.3)+间隔限流防同景连拍），
    失败/零产出降级均匀采样。返回 (frame_paths, duration, method)。"""
    ffmpeg = resolve_ffmpeg()
    if not ffmpeg:
        raise RuntimeError('未找到 ffmpeg，请安装后加入 PATH（macOS: brew install ffmpeg / Linux: apt install ffmpeg）')
    max_frames = max(1, min(int(max_frames or 8), 16))
    dur = _ffprobe_duration(ffmpeg, video_path)
    os.makedirs(out_dir, exist_ok=True)
    pat = os.path.join(out_dir, 'f%02d.jpg')
    method = None
    frames = []

    # 1) 场景检测：阈值 0.3，且每 min(2.0, dur/max_frames) 秒最多一帧（首帧 isnan 放行）
    step = round(min(2.0, (dur or 8.0) / max_frames), 2)
    vf = ("select='gt(scene,0.3)+isnan(prev_selected_t)+gte(t-prev_selected_t,%g)'"
          ",setpts=N/FRAME_RATE/TB" % step)
    try:
        r = subprocess.run(
            [ffmpeg, '-y', '-an', '-i', video_path, '-vf', vf,
             '-frames:v', str(max_frames), '-q:v', '3', pat],
            capture_output=True, timeout=_FRAME_TIMEOUT,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
        frames = sorted(glob.glob(os.path.join(out_dir, 'f*.jpg')))
        if r.returncode == 0 and frames:
            method = 'scene_detect(0.3)'
    except Exception:
        frames = []

    # 2) 降级：均匀采样 fps = max_frames / duration（短视频防超采封顶 4fps）
    if not frames:
        fps = min(max_frames / max(dur or 8.0, 1.0), 4.0)
        try:
            r = subprocess.run(
                [ffmpeg, '-y', '-an', '-i', video_path, '-vf', 'fps=%g' % fps,
                 '-frames:v', str(max_frames), '-q:v', '3', pat],
                capture_output=True, timeout=_FRAME_TIMEOUT,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
            frames = sorted(glob.glob(os.path.join(out_dir, 'f*.jpg')))
            if frames:
                method = 'uniform_fps(%g)' % fps
        except Exception:
            frames = []

    if not frames:
        raise RuntimeError('抽帧失败（ffmpeg 返回空），视频可能损坏或编码不受支持')
    return frames, dur, method


# ---------------------------------------------------------------- ASR
def extract_audio_asr(video_path, out_dir, with_asr=True):
    """ffmpeg 抽单声道 16k 音频（截前 _ASR_MAX_SEC）→ faster-whisper 转写。
    返回 dict：{available, language, text, seconds, reason?}。失败不抛，降级返回 unavailable。"""
    if not with_asr:
        return {'available': False, 'reason': 'asr=off'}
    ffmpeg = resolve_ffmpeg()
    if not ffmpeg:
        return {'available': False, 'reason': 'no ffmpeg'}
    wav = os.path.join(out_dir, 'audio.wav')
    try:
        # 【2026-12-06 实测】新版 ffmpeg（libavformat 62+）-ac/-ar/-t 等输出选项必须放在 -i 之后，
        # 放前面会被当输入选项报 "Option sample_rate not found"。-map 0:a:0 显式选音轨（无声轨时报错走降级）。
        r = subprocess.run(
            [ffmpeg, '-y', '-i', video_path, '-vn', '-map', '0:a:0',
             '-ac', '1', '-ar', '16000', '-t', str(_ASR_MAX_SEC), wav],
            capture_output=True, timeout=_FRAME_TIMEOUT,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
        if r.returncode != 0 or not os.path.isfile(wav) or os.path.getsize(wav) < 1024:
            return {'available': False, 'reason': 'no audio stream or extract failed'}
    except Exception as e:
        return {'available': False, 'reason': 'extract fail: %s' % e}
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return {'available': False, 'reason': 'faster-whisper not installed (pip install faster-whisper)'}
    try:
        model_size = os.environ.get('ZF_ASR_MODEL', 'small')
        model = WhisperModel(model_size, device='auto', compute_type='int8')
        segments, info = model.transcribe(wav, vad_filter=True, language=None)
        parts, t_end = [], 0.0
        for seg in segments:
            parts.append('[%02d:%02d] %s' % (int(seg.start) // 60, int(seg.start) % 60, seg.text.strip()))
            t_end = max(t_end, seg.end)
            if time.time() - _t0_guard > _ASR_TIMEOUT:
                break
        text = '\n'.join(parts).strip()
        if not text:
            return {'available': False, 'reason': 'empty transcript'}
        return {'available': True, 'language': getattr(info, 'language', ''),
                'text': text[:6000], 'seconds': round(t_end, 1)}
    except Exception as e:
        return {'available': False, 'reason': 'asr fail: %s' % e}


# ---------------------------------------------------------------- 视觉汇总
def _vision_chat(content_parts, timeout=_VISION_TIMEOUT):
    """OpenAI 兼容多模态 chat（默认模型 image_url 通道，glm-5.3-flash 等原生多模态已实测），
    走 util_net_guard.gated_urlopen 出域统一闸口。返回 (文本, 模型显示名)；失败抛异常。"""
    if SERVER_DIR not in sys.path:
        sys.path.insert(0, SERVER_DIR)
    import model_config
    from util_net_guard import gated_urlopen
    m = model_config.get_default_model()
    if not m:
        raise RuntimeError('设置里还没有配置任何大模型，请先到「设置 → 大模型配置」添加')
    key = m.get('key') or ''
    endpoint = (m.get('endpoint') or m.get('baseUrl') or '').strip()
    model_id = m.get('modelId') or m.get('id') or ''
    if not endpoint:
        raise RuntimeError('默认大模型「%s」缺少接口地址' % m.get('name'))
    payload = {
        'model': model_id,
        'messages': [{'role': 'user', 'content': content_parts}],
        'max_tokens': 900,
        'temperature': 0.3,
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
    # 出域统一闸口：text 传文本摘要（不含 base64 大块）
    brief = 'video_analyze vision: %s' % json.dumps(
        content_parts[0].get('text', ''), ensure_ascii=False)[:2000]
    last_err = None
    for attempt in range(3):  # 429/5xx 指数退避重试（8s/16s），世界级管线标配
        try:
            with gated_urlopen(req, timeout=timeout, text=brief, actor='video_analyze.py') as resp:
                data = json.loads(resp.read().decode('utf-8'))
            break
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(8 * (attempt + 1))
                continue
            raise
    else:
        raise last_err or RuntimeError('vision request failed')
    text = (((data.get('choices') or [{}])[0].get('message') or {}).get('content') or '').strip()
    if not text:
        raise RuntimeError('模型返回空内容（该模型可能不支持 image_url 视觉输入）')
    return text, '%s(%s)' % (m.get('name'), model_id)


def vision_summarize(frames, asr_text, question):
    """抽帧 + 转写 → 多模态汇总。frames: 本地 jpg 路径列表。返回 (summary, keywords, model_disp)。"""
    parts = [{'type': 'text', 'text': (
        '你是视频理解专家。下面是同一视频按时间顺序抽取的 %d 张关键帧（JPEG）%s。'
        '请回答用户问题：%s\n要求：结论先行，中文，≤400字；末尾单独一行以 KEYWORDS: 开头给 5 个英文逗号分隔检索关键词。'
        % (len(frames),
           ('，以及语音转写（含时间点）：\n%s' % asr_text[:3000]) if asr_text else '（无音轨或 ASR 不可用）',
           question))}]
    for fp in frames:
        with open(fp, 'rb') as f:
            b64 = base64.b64encode(f.read()).decode('ascii')
        parts.append({'type': 'image_url',
                      'image_url': {'url': 'data:image/jpeg;base64,%s' % b64}})
    text, model_disp = _vision_chat(parts)
    kw = []
    km = re.search(r'KEYWORDS?:\s*(.+)', text, re.I)
    if km:
        kw = [k.strip() for k in km.group(1).split(',') if k.strip()][:5]
        text = (text[:km.start()] + text[km.end():]).strip()
    return text, kw, model_disp


# ---------------------------------------------------------------- 安全与下载
def _ensure_in_root(path):
    """本地路径只许项目根内（含 private/），越界拒绝并提示改用 URL 或拷入项目。"""
    p = os.path.normpath(os.path.abspath(path))
    if p.startswith(BASE_DIR + os.sep) or p == BASE_DIR:
        return p
    raise RuntimeError('本地路径越界（仅限项目目录内，如 private/ 或 tmp/）；外部文件请先拷入项目或改用 https 直链')


def _download_video(url, out_dir):
    """https 视频直链下载：guard_fetch（出域闸+SSRF 拦截+仅 https）+ video/* 校验 + 256MB 上限。
    返回 (本地路径, bytes)。"""
    if SERVER_DIR not in sys.path:
        sys.path.insert(0, SERVER_DIR)
    from util_net_guard import guard_fetch
    data, ctype = guard_fetch(url, timeout=120, max_bytes=_URL_MAX_BYTES, require_https=True)
    if not (ctype.startswith('video/') or 'octet-stream' in ctype):
        if not re.search(r'\.(mp4|webm|mov|mkv|avi)(\?|$)', url, re.I):
            raise RuntimeError('URL 不是视频（Content-Type=%s），拒绝下载' % ctype)
    ext = '.mp4'
    m = re.search(r'\.(mp4|webm|mov|mkv|avi)(\?|$)', url, re.I)
    if m:
        ext = '.' + m.group(1).lower()
    fp = os.path.join(out_dir, 'src' + ext)
    with open(fp, 'wb') as f:
        f.write(data)
    return fp, len(data)


def _cleanup_old_jobs():
    """保留最近 _KEEP_JOBS 个作业目录，其余删除（防 tmp 无限膨胀）。"""
    try:
        dirs = sorted(glob.glob(os.path.join(TMP_ROOT, 'job_*')), key=os.path.getmtime)
        for d in dirs[:-_KEEP_JOBS]:
            shutil.rmtree(d, ignore_errors=True)
    except Exception:
        pass


# ---------------------------------------------------------------- 主入口
def analyze_video(source, question=None, max_frames=8, with_asr=True):
    """视频理解主入口。source=本地路径（项目根内）或 https 直链。返回结果 dict（含 ok）。"""
    global _t0_guard
    t0 = time.time()
    question = (question or '总结这个视频的内容、画面与口播要点').strip()[:500]
    job = 'job_%s_%s' % (time.strftime('%H%M%S'), hashlib.sha1(source.encode('utf-8')).hexdigest()[:8])
    out_dir = os.path.join(TMP_ROOT, job)
    os.makedirs(out_dir, exist_ok=True)
    is_url = bool(re.match(r'^https?://', source, re.I))
    try:
        if is_url:
            if not source.lower().startswith('https://'):
                return {'ok': False, 'err': 'URL 仅支持 https'}
            local, size = _download_video(source, out_dir)
            src_label = source[:300]
        else:
            local = _ensure_in_root(source)
            size = os.path.getsize(local) if os.path.isfile(local) else 0
            if not size:
                return {'ok': False, 'err': '文件不存在或为空: %s' % source}
            src_label = local

        frames, dur, method = extract_frames(local, out_dir, max_frames)
        _t0_guard = time.time()
        asr = extract_audio_asr(local, out_dir, with_asr=with_asr)
        summary, keywords, model_disp = vision_summarize(
            frames, asr.get('text') if asr.get('available') else '', question)
        return {
            'ok': True,
            'source': src_label,
            'video': {'duration_sec': dur, 'bytes': size,
                      'frames': len(frames), 'frame_method': method},
            'asr': asr,
            'summary': summary,
            'keywords': keywords,
            'frames_dir': out_dir.replace(BASE_DIR + os.sep, '').replace('\\', '/'),
            'model': model_disp,
            'elapsed_sec': round(time.time() - t0, 1),
        }
    except Exception as e:
        return {'ok': False, 'err': str(e), 'source': source[:300]}
    finally:
        _cleanup_old_jobs()


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print('usage: video_analyze.py <video path|https url> [question]')
        sys.exit(2)
    _r = analyze_video(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    print(json.dumps(_r, ensure_ascii=False, indent=2))
    sys.exit(0 if _r.get('ok') else 1)
