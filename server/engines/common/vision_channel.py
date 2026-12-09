#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
vision_channel — 工具结果图像统一通道（第8组·M1 视觉输入半成品修复 · alpha 2026-12-06）
================================================================================
问题：anthropic_adapter L98-99 `except Exception: pass` 静默吞图；agent_loop 工具结果
无图像概念（12 个构造点全是纯文本 content），工具产出的截图/图片永远到不了模型。

设计（对标 OpenAI tool 消息多模态 + Anthropic tool_result image block）：
  1. 工具结果消息统一携带 `images` 字段（OpenAI 风格 list）：
     url / dataURL / 本地路径 三形态；agent_loop 出域前收集进 ctx。
  2. 能力探测 model_supports_vision(model)：别名表 + 启发式，不支持 → 占位文本降级。
  3. Anthropic adapter：tool_result 原生支持 image block → text+image 混合直通；
     user/assistant image_url 解析失败不再静默 → log.warn + 模型可见占位文本。

线程模型：单请求上下文，无锁；全部函数纯函数（除日志）。
"""
import base64
import logging
import mimetypes
import os
import re

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 1. 模型视觉能力动态探测（别名表 + 启发式；探测不到 fail-closed=不注入图）
# ---------------------------------------------------------------------------

# 已知视觉模型模式（小写子串匹配，对齐各家官方文档 2026-12）
_VISION_MODEL_PATTERNS = [
    'gpt-4o', 'gpt-4.1', 'gpt-4-turbo',              # OpenAI 视觉系
    'o3', 'o4-mini',                                  # OpenAI o 系
    'glm-4v', 'glm-4.5v', 'glm-4.6v', 'chatglm-4v',   # 智谱视觉系
    'qwen-vl', 'qvq', 'qwen2-vl', 'qwen2.5-vl', 'qwen3-vl',  # 阿里视觉系
    'gemini',                                          # Google 全系多模态
    'claude-3', 'claude-4', 'claude-opus', 'claude-sonnet', 'claude-haiku',  # Anthropic
    'doubao-1.5-vision', 'doubao-seed-1-6',            # 字节视觉系
    'kimi-latest', 'moonshot-v1-8k-vision', 'moonshot-v1-32k-vision', 'moonshot-v1-128k-vision',  # 月之暗面
    'grok-4', 'grok-4v',                               # xAI
    'ernie-4.5', 'ernie-vg',                           # 百度
    'hunyuan-vision', 'hunyuan-turbos-vision',         # 腾讯
    'step-1v', 'step-1o',                              # 阶跃星辰
    'yi-vision',                                       # 零一万物
    'internvl',                                        # 书生
    'llama-3.2-90b', 'llama-4',                        # Meta 视觉版
]

# 明确无视觉模式（命中即判否，优先级最高）
_NO_VISION_PATTERNS = [
    'deepseek-chat', 'deepseek-reasoner', 'deepseek-v3', 'deepseek-r1',
    'gpt-3.5', 'gpt-4-turbo-preview', 'gpt-4-32k',
    'gpt-4-0613', 'gpt-4-0314', 'gpt-4-1106', 'gpt-4-0125',
    'glm-4-flash', 'glm-4-air', 'glm-4-plus', 'glm-4-long',
    'qwen-turbo', 'qwen-plus', 'qwen-max', 'qwen2.5-instruct', 'qwen3-',
    'moonshot-v1-8k', 'moonshot-v1-32k', 'moonshot-v1-128k',
    'o1-mini', 'o1-preview',
    'text-', 'doubao-1.5-pro', 'doubao-pro', 'abab',
]

_VISION_MODEL_PATTERNS = [p.lower() for p in _VISION_MODEL_PATTERNS]
_NO_VISION_PATTERNS = [p.lower() for p in _NO_VISION_PATTERNS]

# 通用 -vl / -vision 后缀启发式（子串级别，防别名表漏）
_VL_SUFFIX_RE = re.compile(r'(-vl\b|-vl-|-vision|4v\b|4\.5v|5v\b|seed-1-6|vision-pro)')


def model_supports_vision(model):
    """动态探测模型是否支持图像输入。
    返回 (支持与否 bool, 原因 str)；探测不到 → (False, 'unknown')，
    调用方按不支持处理（占位文本降级），绝不静默。"""
    m = str(model or '').lower().strip()
    if not m:
        return False, 'empty-model'
    for p in _NO_VISION_PATTERNS:
        if p and p in m:
            return False, 'known-text-model'
    for p in _VISION_MODEL_PATTERNS:
        if p in m:
            return True, 'known-vision-model'
    if _VL_SUFFIX_RE.search(m):
        return True, 'vl-suffix-heuristic'
    return False, 'unknown'


# ---------------------------------------------------------------------------
# 2. images[] 规范化：三形态（url / dataURL / 本地路径）→ 统一 dict
# ---------------------------------------------------------------------------

_ALLOWED_MIME = ('image/png', 'image/jpeg', 'image/jpg', 'image/webp', 'image/gif')

_MAX_INLINE_B64_CHARS = 3_800_000   # base64 后约 3.8M 字符（原图 ~2.85MB），控上下文
_MAX_IMAGES_PER_RESULT = 4          # 单条工具结果最多 4 图，防上下文爆炸


def _guess_mime(path):
    m, _ = mimetypes.guess_type(path)
    return m if m in _ALLOWED_MIME else None


def normalize_images(images):
    """把工具给的 images 字段规范化成统一 dict 列表。
    接受 str（路径/dataURL/URL）或 dict（url/path/data+mime）或它们的 list。
    返回 (norm_list, errors)。errors 非空时调用方必须让模型可见（不许静默丢）。"""
    out, errs = [], []
    if images is None:
        return out, errs
    if isinstance(images, (str, dict)):
        images = [images]
    if not isinstance(images, (list, tuple)):
        errs.append('images 字段类型非法: %s' % type(images).__name__)
        return out, errs
    for idx, raw in enumerate(images[:_MAX_IMAGES_PER_RESULT]):
        entry = None
        try:
            if isinstance(raw, str):
                s = raw.strip()
                if s.startswith('data:image/'):
                    entry = {'data': s, 'kind': 'dataurl'}
                elif s.startswith('http://') or s.startswith('https://'):
                    entry = {'url': s, 'kind': 'url'}
                elif os.path.isfile(s):
                    entry = {'path': os.path.abspath(s), 'kind': 'file'}
                else:
                    errs.append('images[%d] 无法识别（非URL/路径/dataURL）: %s' % (idx, s[:80]))
            elif isinstance(raw, dict):
                if raw.get('url'):
                    entry = {'url': str(raw['url']), 'kind': 'url'}
                elif raw.get('path'):
                    p = str(raw['path'])
                    if os.path.isfile(p):
                        entry = {'path': os.path.abspath(p), 'kind': 'file'}
                    else:
                        errs.append('images[%d] 路径不存在: %s' % (idx, p[:120]))
                elif raw.get('data'):
                    entry = {'data': str(raw['data']),
                             'mime': str(raw.get('mime') or 'image/png'),
                             'kind': 'dataurl'}
                else:
                    errs.append('images[%d] dict 缺 url/path/data 键' % idx)
            else:
                errs.append('images[%d] 元素类型非法: %s' % (idx, type(raw).__name__))
        except Exception as _ne:  # 解析异常也必须可见
            errs.append('images[%d] 解析异常: %r' % (idx, _ne))
        if entry:
            out.append(entry)
    if len(images or []) > _MAX_IMAGES_PER_RESULT:
        errs.append('images 超上限 %d 张，已截断（原 %d 张）'
                    % (_MAX_IMAGES_PER_RESULT, len(images)))
    return out, errs


# ---------------------------------------------------------------------------
# 3. Anthropic image block 打包（base64 直通；url 形态交给 source.type=url）
# ---------------------------------------------------------------------------

def load_image_b64(entry):
    """把规范化 entry 变成 (b64str, mime)。
    file → 读盘；dataurl → 拆前缀；超限返回 (None, None)。
    失败一律返回错误信息（第三返回值），调用方必须可见。"""
    kind = entry.get('kind')
    try:
        if kind == 'file':
            path = entry['path']
            mime = _guess_mime(path)
            if not mime:
                return None, None, '不支持的图片类型（仅 png/jpeg/webp/gif）: %s' % path
            size = os.path.getsize(path)
            if size > _MAX_INLINE_B64_CHARS * 3 // 4:
                return None, None, '图片过大(%d字节>上限~2.8MB)不内联: %s' % (size, path)
            with open(path, 'rb') as f:
                b = base64.b64encode(f.read()).decode('ascii')
            return b, ('image/jpg' if mime == 'image/jpg' else mime), ''
        if kind == 'dataurl':
            s = entry['data']
            head = s.split(',', 1)
            if len(head) != 2:
                return None, None, 'dataURL 缺逗号分隔: %s...' % s[:60]
            mime_part = head[0][5:].split(';')[0] or 'image/png'
            if mime_part not in _ALLOWED_MIME:
                return None, None, '不支持的 dataURL mime: %s' % mime_part
            b = head[1]
            if len(b) > _MAX_INLINE_B64_CHARS:
                return None, None, 'dataURL 过大(%d字符)不内联' % len(b)
            return b, ('image/jpg' if mime_part == 'image/jpg' else mime_part), ''
        return None, None, '未知 kind: %s' % kind
    except (OSError, ValueError) as e:
        return None, None, '读图失败: %r' % e


def build_placeholder_text(reason, detail=''):
    """图片无法注入时的模型可见占位文本（禁止静默吞）。"""
    return ('[图片占位·未注入] 原因：%s%s。'
            '图像内容本轮对模型不可见；如需看图请改用文字化路径'
            '（OCR/读页面文本/让工具返回描述）。' % (reason, ('：' + detail) if detail else ''))


def vision_report(images_count, errors):
    """给模型的一行视觉通道报告（跟在 tool 文本结果后），错误永远可见。"""
    parts = []
    if images_count:
        parts.append('[vision] %d 张图已随本结果注入上下文' % images_count)
    for e in (errors or []):
        parts.append('[vision-error] %s' % e)
    return '\n'.join(parts)
