# -*- coding: utf-8 -*-
"""
video_provider.py - 视频生成统一 Provider 抽象（M3 攻坚 2026-12-06 bravo）

对齐 server/tts_stream/providers/ 注册表范式：
  - 每渠道一个注册条目 {name, kind, price_usd, gen, quote, needs_confirm}
  - 统一入口 generate(prompt/image_urls, confirmed=...) 带自动降级路由
  - 报价确认闸对齐 meowa --quote 纪律：付费渠道提交前必须 quote() 先行，
    单价 >= CONFIRM_THRESHOLD_USD 的渠道必须 confirmed=True 才提交（防烧钱）
  - 每次提交/切换落审计 JSONL（private/audit/video_gen_audit.jsonl），切换不静默

渠道总表（2026-12-06 实测摸底）：
  kind=t2v  （文/图生视频，tools/video_gen_engine.py 已有 4 渠道内部自动降级：
             ark seedance-2.0 -> zhipu cogvideox-3 -> minimax hailuo -> siliconflow wan）
  kind=ref2va（多参考图+音频生视频，server/zf_runninghub.py Minimax H3 RH Enhanced，
             单价 $0.6/次 —— 死代码复活：本模块是全仓唯一 import 方）
"""
import json
import os
import threading
import time

_LOCK = threading.Lock()

# ---- 审计落盘（切换/提交留痕，不静默吞错）----
_AUDIT_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           'private', 'audit', 'video_gen_audit.jsonl')


def _audit(event):
    try:
        os.makedirs(os.path.dirname(_AUDIT_PATH), exist_ok=True)
        event = dict(event)
        event.setdefault('ts', time.time())
        with _LOCK:
            with open(_AUDIT_PATH, 'a', encoding='utf-8') as f:
                f.write(json.dumps(event, ensure_ascii=False) + '\n')
    except Exception:
        pass  # 审计失败不阻塞主流程（提交结果本身仍会在返回值中如实上报）


def read_audit(limit=50):
    """读最近 N 条审计（供健康检查/前端展示/互审核查）。"""
    try:
        with open(_AUDIT_PATH, encoding='utf-8') as f:
            lines = f.readlines()[-int(limit):]
        return [json.loads(x) for x in lines if x.strip()]
    except Exception:
        return []


# ---- 报价确认闸（对齐 meowa --quote / --max-credits 纪律）----
CONFIRM_THRESHOLD_USD = float(os.environ.get('ZF_VIDEO_CONFIRM_USD') or '0.1')


def _load_tools_dir():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    p = os.path.join(root, 'tools')
    if p not in os.sys.path:
        os.sys.path.insert(0, p)
    return p


def _load_server_dir():
    p = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if p not in os.sys.path:
        os.sys.path.insert(0, p)
    return p


def _t2v_quote(params):
    """T2V 报价：ark seedance-2.0 约 $0.015/s（480p 官方刊例价），其余渠道暂按 0 计。"""
    dur = 5
    try:
        dur = int(params.get('duration') or 5)
    except Exception:
        pass
    return {'price_usd': round(0.015 * max(5, dur), 4), 'currency': 'USD',
            'basis': 'ark seedance-2.0 480p $0.015/s 刊例价'}


def _t2v_gen(params):
    _load_tools_dir()
    import video_gen_engine as vgen
    return vgen.generate_video(
        prompt=params.get('prompt', ''),
        duration=params.get('duration', 5),
        size=params.get('size', '832x480'),
        model=params.get('model', ''),
        key=params.get('key', ''),
        fps=params.get('fps', 30),
        negative_prompt=params.get('negative_prompt', ''),
        seed=params.get('seed'),
        wait=params.get('wait', True),
        timeout=params.get('timeout', 330),
        image_url=params.get('image_url', ''))


def _ref2va_quote(params):
    _load_server_dir()
    import zf_runninghub as rh
    n = len(params.get('image_urls') or [])
    return {'price_usd': rh.VIDEO_REF2VA_PRICE_USD, 'currency': 'USD',
            'basis': 'RunningHub Minimax-H3-RH-Enhanced ref2va $%s/次，%d 张参考图' % (
                rh.VIDEO_REF2VA_PRICE_USD, n)}


def _ref2va_gen(params):
    _load_server_dir()
    import zf_runninghub as rh
    return rh.generate_video_blocking(
        params.get('image_urls') or [],
        audio_url=params.get('audio_url'),
        video_urls=params.get('video_urls'),
        duration_seconds=params.get('duration_seconds', 5),
        prompt=params.get('prompt', ''),
        resolution=params.get('resolution', '1080p'),
        aspect=params.get('aspect', '9:16'))


# ---- Provider 注册表（新增引擎：加一个条目即可，对齐 tts_stream/providers）----
PROVIDERS = {
    't2v': {
        'name': 'multi-t2v',
        'kind': 't2v',
        'desc': '文/图生视频（ark->zhipu->minimax->siliconflow 内部自动降级）',
        'price_usd': 0.075,      # 5s 刊例参考价
        'needs_confirm': False,  # 低于阈值，但 quote() 始终可用
        'quote': _t2v_quote,
        'gen': _t2v_gen,
    },
    'ref2va': {
        'name': 'runninghub-ref2va',
        'kind': 'ref2va',
        'desc': '多参考图+音频生视频（RunningHub Minimax H3 RH Enhanced）',
        'price_usd': 0.6,        # zf_runninghub.VIDEO_REF2VA_PRICE_USD
        'needs_confirm': True,   # 高单价：必须 confirmed=True 才提交
        'quote': _ref2va_quote,
        'gen': _ref2va_gen,
    },
}


def list_providers():
    out = {}
    for k, p in PROVIDERS.items():
        out[k] = {'name': p['name'], 'kind': p['kind'], 'desc': p['desc'],
                  'price_usd': p['price_usd'], 'needs_confirm': p['needs_confirm'],
                  'confirm_threshold_usd': CONFIRM_THRESHOLD_USD}
    return out


def quote(kind, params=None):
    """报价先行（不提交、不扣费）。kind: t2v / ref2va。"""
    p = PROVIDERS.get(kind)
    if not p:
        return {'ok': False, 'error': '未知渠道类型: %s（可用: %s）' % (kind, ','.join(PROVIDERS))}
    q = p['quote'](params or {})
    q['ok'] = True
    q['kind'] = kind
    q['needs_confirm'] = bool(p['needs_confirm'] or q.get('price_usd', 0) >= CONFIRM_THRESHOLD_USD)
    _audit({'event': 'quote', 'kind': kind, 'price_usd': q.get('price_usd')})
    return q


def generate(kind, params=None, confirmed=False, request_id=''):
    """统一入口：报价确认闸 -> 渠道提交 -> 审计落盘。

    kind=t2v    文/图生视频（params: prompt/image_url/duration/size/fps/...）
    kind=ref2va 图+音生视频（params: image_urls[]/audio_url/duration_seconds/...）
    confirmed   高单价渠道（needs_confirm 或报价>=阈值）必须显式传 True
    """
    p = PROVIDERS.get(kind)
    if not p:
        return {'ok': False, 'error': '未知渠道类型: %s' % kind}
    params = params or {}
    # 报价确认闸（meowa 纪律：无报价不提交）
    q = p['quote'](params)
    need = bool(p.get('needs_confirm') or q.get('price_usd', 0) >= CONFIRM_THRESHOLD_USD)
    if need and not confirmed:
        return {'ok': False, 'need_confirm': True, 'price': q,
                'error': '该渠道预估 $%s/次，超过确认阈值 $%s。请先调用 quote(kind=%s) 查看'
                         '报价，确认后带 confirmed=true 重试（对齐 meowa 报价先行纪律）' % (
                             q.get('price_usd'), CONFIRM_THRESHOLD_USD, kind)}
    t0 = time.time()
    r = p['gen'](params)
    r.setdefault('provider_kind', kind)
    r['latency_ms'] = int((time.time() - t0) * 1000)
    _audit({'event': 'generate', 'kind': kind, 'ok': bool(r.get('ok')),
            'confirmed': bool(confirmed), 'price_usd': q.get('price_usd'),
            'provider': r.get('provider'), 'request_id': request_id,
            'error': (r.get('error') or '')[:200]})
    return r


def health():
    """健康总览：注册表 + 最近审计尾部（含各渠道最近成功/失败）。"""
    out = {'ok': True, 'providers': list_providers(), 'audit_tail': read_audit(10)}
    for k, p in PROVIDERS.items():
        try:
            q = p['quote']({})
            out['providers'][k]['quote_ok'] = bool(q and q.get('price_usd') is not None)
        except Exception as e:
            out['providers'][k]['quote_ok'] = False
            out['providers'][k]['quote_err'] = str(e)[:120]
    return out
