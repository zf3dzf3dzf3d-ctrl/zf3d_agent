#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""image_gen - AI文生图"""

import re
import json
import math
import urllib.parse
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
        _eg = _egc('tool', 'outbound', getattr(req, 'full_url', ''), actor='image_gen')
        if _eg.get('decision') == 'block':
            raise _ue.URLError('egress blocked: kill_switch on / policy deny / sensitive scan')
    except _ue.URLError:
        raise
    except Exception:
        raise _ue.URLError('egress blocked: gate check failed (fail-closed)')
    return _uq.urlopen(req, timeout=timeout)

TOOL_NAME = 'image_gen'


def _parse_size(size_str):
    """解析尺寸字符串为 width, height"""
    try:
        parts = size_str.lower().split('x')
        w = int(parts[0])
        h = int(parts[1])
        return w, h
    except Exception:
        return 1024, 1024


# ===== 图片修改（多图编辑）辅助 =====
def _api_keys_map():
    """读取 private/api_keys.json -> {名称/id: key}"""
    result = {}
    try:
        import sys
        for p in ('server', '.'):
            if p not in sys.path:
                sys.path.insert(0, p)
        from model_config import API_KEYS_FILE
        with open(API_KEYS_FILE, encoding='utf-8') as f:
            result = (json.load(f) or {}).get('keys', {}) or {}
    except Exception:
        pass
    return result


def _chat_models_from_config():
    """从 models.json 取可用对话系模型列表（供图片编辑多模态通道使用）"""
    models = []
    try:
        import sys
        for p in ('server', '.'):
            if p not in sys.path:
                sys.path.insert(0, p)
        from model_config import load_models_config
        cfg = load_models_config(include_key=True)
        raw = (cfg or {}).get('list', []) if isinstance(cfg, dict) else (cfg or [])
        keys = _api_keys_map()
        for m in raw:
            if not isinstance(m, dict):
                continue
            mid = str(m.get('modelId') or m.get('id') or '').strip()
            ep = str(m.get('endpoint') or m.get('baseUrl') or '').strip()
            if not mid or not ep:
                continue
            if '/images/' in ep or ep.endswith('/images/generations'):
                continue  # 生图专用端点不支持多模态消息格式
            key = m.get('apiKey') or m.get('key') or ''
            if not key:
                key = keys.get(m.get('name', '')) or keys.get(m.get('id', '')) or ''
            models.append({
                'modelId': mid,
                'endpoint': ep,
                'key': key,
                'name': m.get('name') or mid,
                'visionInput': bool(m.get('visionInput')),
                'enabled': m.get('enabled', True),
                'visible': m.get('visible', True),
                'imageGen': bool(m.get('imageGen')),
            })
    except Exception:
        pass
    return models


def _match_chat_model(model_id=None):
    """按 modelId 匹配编辑通道模型；未指定时回退到第一个启用且支持视觉输入的模型"""
    models = [m for m in _chat_models_from_config() if m.get('enabled')]
    if not models:
        return None
    if model_id:
        want = str(model_id).strip().lower()
        for m in models:
            if m['modelId'].lower() == want:
                return m
    for m in models:
        if m.get('visionInput'):
            return m
    return models[0]


def _extract_image_from_text(text):
    """从模型回复文本里提取图片：优先 dataURL，其次 markdown/裸 URL"""
    if not text:
        return ''
    text = str(text)
    m = re.search(r'data:image/[a-zA-Z]+;base64,[A-Za-z0-9+/=\s]+', text)
    if m:
        return m.group(0).strip()
    m = re.search(r'!\[[^\]]*\]\((https?://[^)\s]+)\)', text)
    if m:
        return m.group(1).strip()
    m = re.search(r'(https?://[^\s"\'<>]+\.(?:png|jpe?g|webp|gif)(?:\?[^\s"\'<>]*)?)', text, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return ''


def _multimodal_image_edit(prompt, size, model_id, image_urls):
    """通过 OpenAI 兼容 chat/completions 多模态接口做多图编辑。
    image_urls 顺序即导入顺序（前端已按 上→下、左→右 编号），prompt 中 @图片N 对应第 N 张。
    """
    info = _match_chat_model(model_id)
    if not info:
        return {'error': '未找到可用于图片编辑的对话模型（请在模型配置中添加并填好 API Key）'}
    if not info.get('key'):
        return {'error': '图片编辑模型缺少 API Key（请在模型配置中设置: ' + info['modelId'] + '）'}
    n = len(image_urls)
    full_prompt = (
        '你是专业的图片编辑引擎。用户提供了 %d 张参考图，按传入顺序依次编号为：'
        % n + ('、'.join('图片%d' % (i + 1) for i in range(n))) +
        '。提示词中的 @图片N 即对应第 N 张参考图。\n'
        '请严格按要求编辑/合成图片，直接输出一张结果图片（不要只输出文字说明）：\n' + prompt
    )
    content = [{'type': 'text', 'text': full_prompt}]
    for u in image_urls:
        content.append({'type': 'image_url', 'image_url': {'url': u}})
    w, h = _parse_size(size)
    payload = {
        'model': info['modelId'],
        'messages': [{'role': 'user', 'content': content}],
        'max_tokens': 4096,
    }
    req = urllib.request.Request(
        info['endpoint'], data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + info['key']})
    try:
        with _egress_gated_urlopen(req, timeout=300) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        msg = ((data.get('choices') or [{}])[0].get('message') or {})
        # 部分 OpenAI 兼容网关会把图片放到 message.images
        img_url = ''
        for it in (msg.get('images') or []):
            u = it.get('image_url', {}).get('url', '') if isinstance(it, dict) else ''
            if u:
                img_url = u
                break
        if not img_url:
            img_url = _extract_image_from_text(msg.get('content'))
        if not img_url:
            brief = str(msg.get('content') or '')[:200]
            return {'error': '图片编辑模型未返回图片：' + (brief or json.dumps(data, ensure_ascii=False)[:200])}
        return {'ok': True, 'url': img_url, 'provider': 'chat-multimodal',
                'model': info['modelId'], 'size': '%dx%d' % (w, h)}
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode('utf-8', 'ignore')[:300]
        except Exception:
            detail = ''
        return {'error': '图片编辑请求失败 HTTP %s: %s' % (e.code, detail)}
    except Exception as e:
        return {'error': '图片编辑异常: ' + str(e)}


# ===== MiniMax 生图（image-01）=====
# 端点 POST /v1/image_generation（OpenAI 兼容鉴权 Authorization: Bearer <key>）
# 文生图：{model, prompt, aspect_ratio, response_format, n}
# 图生图：额外传 subject_reference=[{type: character|face|object, image_file: <url或base64>}]
def _minimax_image_models():
    """返回 {modelId: {'endpoint':..., 'key':..., 'name':...}} 来自模型配置（imageGen=True 且 minimax）"""
    result = {}
    try:
        import sys
        for p in ('server', '.'):
            if p not in sys.path:
                sys.path.insert(0, p)
        from model_config import load_models_config
        cfg = load_models_config(include_key=True)
        models = (cfg or {}).get('list', []) if isinstance(cfg, dict) else (cfg or [])
        for m in models:
            if not m.get('imageGen'):
                continue
            mid = m.get('modelId') or m.get('id') or ''
            if not mid:
                continue
            if 'minimax' not in (str(m.get('provider', '')) + str(m.get('endpoint', ''))).lower():
                continue
            key = m.get('apiKey') or m.get('key') or ''
            if not key:
                try:
                    from model_config import _load_keys_map
                    km = _load_keys_map() or {}
                    key = km.get(m.get('name', '')) or km.get(m.get('id', '')) or km.get(m.get('keyRef', '')) or ''
                except Exception:
                    key = ''
            result[mid] = {'endpoint': m.get('endpoint') or m.get('baseUrl') or '',
                           'key': key, 'name': m.get('name') or mid}
    except Exception:
        pass
    return result


def _minimax_generate(prompt, size, model_id, image_url=None, n=1, aspect_ratio=''):
    """调用 MiniMax /v1/image_generation，返回 {'url':...} 或 {'error':...}"""
    info = _minimax_image_models().get(model_id)
    if not info:
        return {'error': '未找到 MiniMax 生图模型配置: ' + str(model_id)}
    endpoint = info['endpoint']
    key = info['key']
    if not endpoint or not key:
        return {'error': 'MiniMax 生图缺少 endpoint 或 API Key（请在模型配置中设置）'}
    payload = {
        'model': model_id,
        'prompt': prompt,
        'response_format': 'url',
        'n': max(1, int(n or 1)),
    }
    # 尺寸换算为 aspect_ratio（MiniMax 用比例而非像素；比例不在白名单时回退 width/height）
    w, h = _parse_size(size)
    if not aspect_ratio:
        g = math.gcd(max(1, w), max(1, h))
        cand = '%d:%d' % (max(1, w // g), max(1, h // g))
        allowed = ('1:1', '2:3', '3:2', '3:4', '4:3', '9:16', '16:9', '21:9')
        if cand in allowed:
            aspect_ratio = cand
    if aspect_ratio:
        payload['aspect_ratio'] = aspect_ratio
    else:
        # 比例不在官方白名单：给 width/height（512~2048，8 的倍数）
        payload['width'] = max(512, min(2048, (w // 8) * 8 or 512))
        payload['height'] = max(512, min(2048, (h // 8) * 8 or 512))
    if image_url:
        # 图生图：参考图（character 保持人物一致 / object 保持物体一致）
        payload['subject_reference'] = [{'type': 'character', 'image_file': image_url}]
    req = urllib.request.Request(endpoint, data=json.dumps(payload).encode('utf-8'),
                                 headers={'Content-Type': 'application/json',
                                          'Authorization': 'Bearer ' + key})
    try:
        with _egress_gated_urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode('utf-8', 'ignore')[:400]
        except Exception:
            detail = ''
        return {'error': 'MiniMax 生图失败 HTTP %s: %s' % (e.code, detail)}
    except Exception as e:
        return {'error': 'MiniMax 生图异常: ' + str(e)}
    br = data.get('base_resp') or {}
    if isinstance(br, dict) and br.get('status_code') not in (0, None):
        return {'error': 'MiniMax 生图业务失败 %s: %s' % (br.get('status_code'), br.get('status_msg'))}
    d = data.get('data') or {}
    urls = []
    items = []
    if isinstance(d, dict):
        items = d.get('image_urls') or d.get('images') or []
    elif isinstance(d, list):
        items = d
    for it in items:
        if isinstance(it, str):
            urls.append(it)
        elif isinstance(it, dict):
            u = it.get('url') or it.get('image_url') or ''
            if u:
                urls.append(u)
    if not urls:
        return {'error': 'MiniMax 生图未返回图片: ' + json.dumps(data, ensure_ascii=False)[:300]}
    return {'ok': True, 'url': urls[0], 'urls': urls, 'provider': 'minimax',
            'model': model_id, 'size': str(w) + 'x' + str(h)}


# ===== 火山方舟视觉模型（如 Seedream 5.0 Lite / doubao-seedream-*）=====
# 与模型配置(models.json)联动：通过 modelId 匹配 imageGen 模型，取其 endpoint + apiKey
def _ark_image_models():
    """返回 {modelId: {'endpoint':..., 'key':..., 'name':...}} 来自模型配置"""
    result = {}
    try:
        import sys
        for p in ('server', '.'):
            if p not in sys.path:
                sys.path.insert(0, p)
        from model_config import load_models_config
        cfg = load_models_config(include_key=True)
        models = (cfg or {}).get('list', []) if isinstance(cfg, dict) else (cfg or [])
        for m in models:
            if not m.get('imageGen'):
                continue
            mid = m.get('modelId') or m.get('id') or ''
            if not mid:
                continue
            key = m.get('apiKey') or m.get('key') or ''
            if not key:
                # 从 api_keys.json 取（keyRef/名称映射）
                try:
                    from model_config import API_KEYS_FILE
                    keys = json.load(open(API_KEYS_FILE, encoding='utf-8')).get('keys', {})
                    key = keys.get(m.get('name', '')) or keys.get(m.get('id', '')) or ''
                except Exception:
                    key = ''
            result[mid] = {'endpoint': m.get('endpoint') or m.get('baseUrl') or '',
                           'key': key, 'name': m.get('name') or mid}
    except Exception:
        pass
    return result


def _ark_generate(prompt, size, model_id, image_url=None):
    """调用火山方舟 /images/generations 接口，返回 {'url':...} 或 {'error':...}"""
    info = _ark_image_models().get(model_id)
    if not info:
        return {'error': '未找到视觉模型配置: ' + model_id}
    endpoint = info['endpoint']
    key = info['key']
    if not endpoint or not key:
        return {'error': '视觉模型缺少 endpoint 或 API Key（请在模型配置中设置）'}
    w, h = _parse_size(size)
    # Seedream 5.0 Lite 要求总像素至少 3686400（约 2048x1800）；小于则等比放大到最小像素
    # （仅对 doubao-seedream 系列生效；其他渠道如智谱 CogView 分辨率上限低，不能强制放大）
    if str(model_id).startswith('doubao-seedream') and w * h < 3686400:
        scale = (3686400.0 / (w * h)) ** 0.5
        w = max(1, int(w * scale + 0.5)); h = max(1, int(h * scale + 0.5))
    payload = {'model': model_id, 'prompt': prompt, 'size': str(w) + 'x' + str(h),
               'response_format': 'url', 'watermark': False}
    if image_url:
        payload['image'] = image_url  # 图生图（Seedream 支持 image 参数）
    req = urllib.request.Request(endpoint, data=json.dumps(payload).encode('utf-8'),
                                 headers={'Content-Type': 'application/json',
                                          'Authorization': 'Bearer ' + key})
    try:
        with _egress_gated_urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        url = ''
        d = data.get('data') or {}
        if isinstance(d, dict):
            items = d.get('images') or d.get('data') or []
            if items and isinstance(items[0], dict):
                url = items[0].get('url') or items[0].get('image_url') or ''
        elif isinstance(d, list) and d and isinstance(d[0], dict):
            url = d[0].get('url') or ''
        if not url:
            return {'error': '火山方舟视觉模型未返回图片: ' + json.dumps(data, ensure_ascii=False)[:300]}
        return {'ok': True, 'url': url, 'provider': 'ark', 'model': model_id, 'size': str(w) + 'x' + str(h)}
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode('utf-8', 'ignore')[:300]
        except Exception:
            detail = ''
        return {'error': '火山方舟生图失败 HTTP %s: %s' % (e.code, detail)}
    except Exception as e:
        return {'error': '火山方舟生图异常: ' + str(e)}


def handle(body, ctx):
    """处理工具请求"""
    try:
        action = body.get('action', 'generate')
        prompt = body.get('prompt', '')
        size = body.get('size', '1024x1024')
        model = body.get('model')
        image_url = body.get('image_url')

        # ===== 图片修改（多图编辑）：image_urls 顺序即前端导入顺序（上→下、左→右 编号图片1..N）=====
        image_urls = [str(u) for u in (body.get('image_urls') or []) if str(u or '').strip()]
        if action == 'edit_multi' or len(image_urls) >= 2:
            if not prompt:
                ctx.send_json({'ok': False, 'error': '请输入修改要求（可用 @图片N 引用第 N 张参考图）'})
                return
            r = _multimodal_image_edit(prompt, size, model, image_urls)
            ctx.send_json(r)
            return

        # action=status 时返回各渠道状态
        if action == 'status':
            providers = {'pollinations': True, 'siliconflow': True, 'zhipu': True}
            try:
                ark = _ark_image_models()
                for mid, info in ark.items():
                    providers[info['name'] or mid] = bool(info.get('key'))
            except Exception:
                pass
            try:
                mm = _minimax_image_models()
                for mid, info in mm.items():
                    providers[info['name'] or mid] = bool(info.get('key'))
            except Exception:
                pass
            ctx.send_json({'ok': True, 'providers': providers})
            return

        if not prompt:
            ctx.send_json({'ok': False, 'error': '需要提供 prompt 参数'})
            return

        # ===== MiniMax 生图：model 匹配 models.json 里的 imageGen 模型（provider=minimax）→ 走 MiniMax =====
        mm_models = _minimax_image_models()
        if model and (model in mm_models or str(model).startswith('image-0')):
            r = _minimax_generate(prompt, size, model, image_url)
            ctx.send_json(r)
            return

        # ===== 视觉模型联动：model 匹配 models.json 里的 imageGen 模型（如 doubao-seedream-5.0-lite）→ 走火山方舟 =====
        ark_models = _ark_image_models()
        if model and (model in ark_models or str(model).startswith('doubao-seedream') or str(model).startswith('doubao-seed') or str(model).startswith('cogview')):
            r = _ark_generate(prompt, size, model, image_url)
            ctx.send_json(r)
            return

        # 先尝试导入项目内的 image_gen 模块
        try:
            import image_gen as _img
            if image_url:
                # 图生图模式
                r = _img.generate_image(prompt, size=size, model=model, image_url=image_url)
            else:
                r = _img.generate_image(prompt, size=size, model=model)
            if isinstance(r, dict) and r.get('url'):
                r.setdefault('ok', True)
                ctx.send_json(r)
            elif isinstance(r, dict):
                r.setdefault('ok', True)
                ctx.send_json(r)
            else:
                ctx.send_json({'ok': True, 'url': str(r), 'provider': 'project_module'})
            return
        except ImportError:
            pass  # 回退到 pollinations
        except Exception:
            # 项目模块导入成功但执行出错，尝试回退
            pass

        # 回退: pollinations 免费API
        w, h = _parse_size(size)
        encoded = urllib.parse.quote(prompt, safe='')
        poll_url = f'https://image.pollinations.ai/prompt/{encoded}?width={w}&height={h}&nologo=true'

        # 如果有 image_url，作为参考传入（pollinations 不支持图生图，但URL仍可用）
        if image_url:
            encoded_ref = urllib.parse.quote(image_url, safe='')
            poll_url += f'&image={encoded_ref}'

        ctx.send_json({
            'ok': True,
            'url': poll_url,
            'provider': 'pollinations',
            'prompt': prompt,
            'size': f'{w}x{h}'
        })
    except Exception as e:
        ctx.send_json({'ok': False, 'error': str(e)})
