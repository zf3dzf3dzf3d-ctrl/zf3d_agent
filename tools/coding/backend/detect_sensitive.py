#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""detect_sensitive - 敏感词检测"""


TOOL_META = {
    'capability': ['fs', 'meta'],
    'risk': 'safe',
    'rw': 'r',
    'idempotent': True,
    'scope': '只读检测文件/文本敏感信息，含路径守卫 fail-closed',
}

TOOL_NAME = 'detect_sensitive'

_ADS = ["最","最好","最大","最小","最多","最低","最高","最优","最强","最先进","第一","顶级","极品","绝对","万能","百分百","100%","国家级","世界级","全网第一","销量第一","排名第一","唯一","首个","首家","独家","冠军","之王","之最","巅峰","终极","完美","空前","绝后","史无前例"]
_PLATFORM = ["加微信","加V信","加q群","加QQ群","微信号","vx","VX","免费领","零成本","躺赚","日入过万","月入十万","暴利","刷单","刷销量","刷好评","代刷","特效药","包治百病","药到病除","根治"]
_POLITICAL = ["法轮功","六四","天安门事件","藏独","疆独","台独","颠覆国家","反华","辱华"]


def handle(body, ctx):
    text = body.get('text', '')
    if not text and body.get('path'):
        # 【修复 2026-12-04·foxtrot车道 #100】任意路径读加统一路径守卫（与 search_in_files 同口径）：
        # 原实现可探测项目外/私有区任意文件存在性与前 50KB 内容。私有目录硬拒；
        # 项目外路径经 _pathguard 判定，拒绝时回 reason 不回显文件系统差异
        try:
            import os as _os
            from tools.coding.backend import _private_guard as _priv
            _p = _os.path.abspath(str(body['path']))
            if _priv.is_private(_p):
                ctx.send_json({'ok': False, 'error': '路径在应用私有目录，禁止读取', 'tool': TOOL_NAME})
                return
            from tools.coding.backend import _pathguard as _pg
            _okp, _errp = _pg.check(_p, getattr(ctx, 'project_dir', None))
            if not _okp:
                ctx.send_json({'ok': False, 'error': '路径被守卫拒绝: ' + str(_errp), 'tool': TOOL_NAME})
                return
            # 【fix3#100 2026-12-04 echo车道】项目外 auto 放行改 ask（审计#100）：
            # _pathguard 对项目外路径的宽松判定（err='auto'）不再直接放行——
            # 读项目外任意文件需用户明确同意（回 need_confirm 由调用方确认后续跑）。
            if _errp == 'auto':
                # 【fix4 F-13 2026-12-05】回滚 check() 刚落盘的永久白名单条目（对齐 write.py P0#8 口径）：
                # _pathguard.check 对项目外路径先斩后奏——判定'auto'前已把目录永久写入白名单，
                # 本工具原为五个调用方中唯一不做回滚的，读一次项目外路径即留下永久放行条目。
                try:
                    import os as _osr
                    _d = _osr.path.dirname(_osr.path.abspath(str(body['path'])))
                    _wl = getattr(_pg, '_whitelist', None)
                    if _wl is not None and _d in _wl:
                        _wl.remove(_d)
                        _save = getattr(_pg, '_save_whitelist', None)
                        if callable(_save):
                            _save()
                except Exception:
                    pass  # 回滚失败不影响拒绝主逻辑
                ctx.send_json({'ok': False, 'need_confirm': True,
                               'message': '目标在项目目录之外（fix3#100）：读项目外任意文件需用户明确同意，'
                                          '请在对话中与用户确认后再继续，本次暂不读取（临时白名单条目已回滚）。', 'tool': TOOL_NAME})
                return
        except Exception as _ge:
            # 【fix3#100 2026-12-04 echo车道】守卫异常 fail-closed（审计#100）：授权类检查
            # 自身出错必须拒绝而非放行——原 pass 等于「守坏失效=免费通行」，攻击者只需
            # 诱导守卫抛异常即可绕过。守卫模块缺失同样拒绝（可读性损失可接受）。
            import sys as _sys
            print('[detect_sensitive] 路径守卫异常(fail-closed拒绝): %r' % (_ge,), file=_sys.stderr)
            ctx.send_json({'ok': False, 'error': '路径守卫异常，fail-closed 拒绝（fix3#100）；'
                                                '如属误拦请上报排查守卫模块', 'tool': TOOL_NAME})
            return
        try:
            with open(body['path'], 'r', encoding='utf-8', errors='replace') as f:
                text = f.read(50000)
        except Exception as e:
            ctx.send_json({'ok': False, 'error': '读取文件失败: ' + str(e), 'tool': 'detect_sensitive'})
            return

    if not text:
        ctx.send_json({'ok': False, 'error': '未提供文本内容', 'tool': 'detect_sensitive'})
        return

    cats = (body.get('categories') or '').lower()
    found = []

    def scan(word_list, cat_name):
        for w in word_list:
            idx = 0
            while True:
                idx = text.find(w, idx)
                if idx < 0:
                    break
                found.append({'word': w, 'category': cat_name, 'position': idx})
                idx += len(w)

    if not cats or '广告' in cats:
        scan(_ADS, '广告法极限词')
    if not cats or '平台' in cats:
        scan(_PLATFORM, '平台违规词')
    if not cats or '政治' in cats:
        scan(_POLITICAL, '政治敏感词')

    if not found:
        ctx.send_json({'ok': True, 'found': [], 'message': '🚨 敏感词检测：未发现敏感词。', 'tool': 'detect_sensitive'})
    else:
        lines = ['🚨 敏感词检测：发现 %d 处敏感词\n' % len(found)]
        for i, item in enumerate(found):
            lines.append('%d. [%s] "%s" — 位置 %d' % (i + 1, item['category'], item['word'], item['position']))
        ctx.send_json({'ok': True, 'found': found, 'message': '\n'.join(lines), 'tool': 'detect_sensitive'})
