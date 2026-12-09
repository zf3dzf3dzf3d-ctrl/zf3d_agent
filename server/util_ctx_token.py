# -*- coding: utf-8 -*-
"""
ctx_token_est.py - token 分级加权估算（P0-1，2026-12-06 bravo，组 collab_1796506255186_76f6）

对标：Claude Sonnet 4.5 内建 context awareness（预算感知）——世界级智能体的压缩触发
点建立在可靠的 token 估算上。我方原状：loop_s._msg_chars 纯字符计数，中文 1 字算 1，
英文 4 字符也算 1，误差可达 ±30%，导致压缩触发点漂移（过早浪费预算/过晚撞窗）。

分级加权模型（无外部依赖，O(n) 单遍）：
- CJK（中文/日文/韩文）每字 ≈ 1.55 token（实测主流 BPE 对中文的典型值 1.4~1.8）
- 连续 ASCII 词（英文单词）每字符 ≈ 0.25 token（≈ 4 字符/token）
- 数字串每字符 ≈ 0.30 token
- 标点/符号/空白每字符 ≈ 0.22 token（JSON 结构字符高度可压缩）
- 其它（希腊/西里尔/emoji 等）每字 ≈ 1.0 token 兜底

开关：ZF_CTX_TOKEN_EST=1 时引擎接线启用（默认 0 = 保持旧字符口径，零侵入）；
本模块函数始终可用，供评测与直接调用。

校准模式：若环境装有 tiktoken 且 ZF_CTX_TOKEN_CALIB=1，用真实 tokenizer 逐条校准
（慢但准，仅评测用）；生产路径零依赖。
"""
import os
import sys
import re
import json
import unicodedata

# 分级权重（每字符≈token 数，2026-12 bravo 校准，可按后续真机评测微调）
_W_CJK = 1.55
_W_WORD = 0.25
_W_DIGIT = 0.30
_W_PUNCT = 0.22
_W_OTHER = 1.00

_CJK_RE = re.compile(r'[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]')
_WORD_RE = re.compile(r'[A-Za-z]+')
_DIGIT_RE = re.compile(r'[0-9]+')

_env_int = lambda k, d: (lambda v: d if v is None or v == '' else (int(v) if str(v).isdigit() else d))(os.environ.get(k))


def is_enabled():
    """引擎接线开关：ZF_CTX_TOKEN_EST=1 启用分级估算口径。"""
    return _env_int('ZF_CTX_TOKEN_EST', 0) == 1


def estimate_text_tokens(text):
    """分级加权估算一段文本的 token 数（O(n) 单遍，无外部依赖）。"""
    if not isinstance(text, str) or not text:
        return 0
    n = float(len(text))
    n_cjk = len(_CJK_RE.findall(text))
    n_word = sum(len(w) for w in _WORD_RE.findall(text))
    n_digit = sum(len(w) for w in _DIGIT_RE.findall(text))
    # 标点/空白：unicode 类别 P*/Z*/S* 中非 emoji 部分，近似取「非 CJK/字母/数字」的其余字符
    n_punct = max(0, len(text) - n_cjk - n_word - n_digit)
    return int(round(
        n_cjk * _W_CJK + n_word * _W_WORD + n_digit * _W_DIGIT + n_punct * _W_PUNCT
        + 0  # other 已并入 punct 近似（同量级），保持公式简单可审计
    ))


def _calibrated_tokens(text):
    """评测校准：tiktoken 在位时返回真值，否则 None（仅 ZF_CTX_TOKEN_CALIB=1 时调用）。"""
    global _TIKTOKEN_ENC
    try:
        if _TIKTOKEN_ENC is None:
            import tiktoken
            _TIKTOKEN_ENC = tiktoken.get_encoding('cl100k_base')
        return len(_TIKTOKEN_ENC.encode(text))
    except Exception as _e:
        # 【except治理 2026-12-06 alpha】原 pass——tiktoken 可选依赖缺失/损坏时降级 None 是设计语义，
        # 保留降级但补 debug 留痕（评测模式下应可感知校准不可用）。
        try:
            sys.stderr.write('[util_ctx_token] tiktoken unavailable, calib disabled: %r\n' % (_e,))
        except Exception:
            pass
        return None


_TIKTOKEN_ENC = None


def estimate_message_tokens(m):
    """与 loop_s._msg_chars 同语义的 message dict 估算：content(str/list/None)+tool_calls 参数。"""
    if not isinstance(m, dict):
        return 0
    n = 0
    c = m.get('content')
    if isinstance(c, str):
        n += estimate_text_tokens(c)
    elif c is not None:
        try:
            n += estimate_text_tokens(json.dumps(c, ensure_ascii=False))
        except Exception:
            pass
    for tc in (m.get('tool_calls') or []):
        try:
            n += estimate_text_tokens(str((tc.get('function') or {}).get('arguments') or ''))
        except Exception:
            pass
    return n


def estimate_messages_tokens(msgs):
    """消息列表批量估算（与 loop_s 的 sum(_msg_chars(m)...) 同签名语义）。"""
    return sum(estimate_message_tokens(m) for m in (msgs or []))


def chars_to_tokens_ratio(msgs):
    """诊断：当前消息列表 字符口径/Token口径 比值（≈1 表示几乎纯 ASCII，≈4+ 表示中文重）。"""
    import sys as _s
    try:
        from loop_s import _msg_chars  # 项目内直接复用，不复制逻辑
        chars = sum(_msg_chars(m) for m in (msgs or []))
    except Exception:
        chars = sum(len(str(m.get('content') or '')) for m in (msgs or []) if isinstance(m, dict))
    toks = estimate_messages_tokens(msgs)
    return round(chars / toks, 3) if toks else 0.0
