# -*- coding: utf-8 -*-
"""gen_plugin_hash_allow.py —— 插件 manifest hash 白名单生成器（fix3#58① 配套，v52）。

背景：kernel_mgr._validate_manifest 的来源校验需要 server/data/plugin_hash_allow.json
（id -> sha256(manifest.json)）。文件缺失时退化为 legacy trusted-flag 兼容（41/42 存量
无 trusted 标记 → 重启即全部 invalid 的地雷）。本脚本生成/刷新该基线：
  - 复刻 kernel_mgr.scan() 对 plugins/ 根的遍历口径（_/. 开头目录跳过）
  - 键 = manifest.id（与校验器同键）；哈希对象 = 校验器同款读取路径
    （_PLUGIN_ROOT/<id>/manifest.json；id 与目录名不一致时回退实际扫描路径并在输出标注）
  - mode./engine. 两体系不经过 _validate_manifest，不参与白名单

用法：py tools/gen_plugin_hash_allow.py        # 生成/刷新
      py tools/gen_plugin_hash_allow.py --check  # 只校验现网 manifest 与白名单是否一致
"""
import hashlib
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_PLUGIN_ROOT = os.path.join(_ROOT, 'plugins')
_OUT = os.path.join(_ROOT, 'server', 'data', 'plugin_hash_allow.json')


def _iter_plugins():
    """复刻 kernel_mgr.scan() plugins/ 根口径：yield (dirname, manifest_dict, manifest_path)。"""
    if not os.path.isdir(_PLUGIN_ROOT):
        return
    for d in sorted(os.listdir(_PLUGIN_ROOT)):
        if d.startswith('_') or d.startswith('.'):
            continue
        mpath = os.path.join(_PLUGIN_ROOT, d, 'manifest.json')
        if not os.path.isfile(mpath):
            continue
        try:
            with open(mpath, 'r', encoding='utf-8-sig') as f:
                m = json.load(f)
            if isinstance(m, dict) and m.get('id'):
                yield d, m, mpath
        except Exception as e:
            print('[skip] %s: manifest 解析失败 %s' % (d, e))


def main():
    check_only = '--check' in sys.argv
    allow = {}
    if os.path.isfile(_OUT):
        try:
            with open(_OUT, 'r', encoding='utf-8') as f:
                allow = json.load(f)
        except Exception as e:
            print('[warn] 现有白名单解析失败，将重建: %s' % e)
            allow = {}
    out = {}
    drift = []
    n = 0
    for d, m, mpath in _iter_plugins():
        pid = str(m.get('id') or d)
        # 与校验器同款读取路径：<id>/manifest.json；目录名≠id 时回退实际路径并标注
        vpath = os.path.join(_PLUGIN_ROOT, pid, 'manifest.json')
        if not os.path.isfile(vpath):
            vpath = mpath
        with open(vpath, 'rb') as f:
            h = hashlib.sha256(f.read()).hexdigest()
        out[pid] = h
        n += 1
        tag = '' if pid == d else '（注意：目录名 %s ≠ id %s，校验器读取 %s）' % (d, pid, os.path.relpath(vpath, _ROOT))
        if check_only and pid in allow and allow[pid] != h:
            drift.append(pid)
            print('[DRIFT] %s manifest 已变，白名单未刷新%s' % (pid, tag))
        elif check_only and pid not in allow:
            print('[NEW] %s 不在白名单%s' % (pid, tag))
    if check_only:
        print('----')
        print('插件总数 %d | 漂移 %d | mode./engine. 不参与白名单' % (n, len(drift)))
        return 1 if drift else 0
    os.makedirs(os.path.dirname(_OUT), exist_ok=True)
    tmp = _OUT + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, _OUT)
    print('已写入 %s：%d 个插件基线（新增/刷新均覆盖）' % (os.path.relpath(_OUT, _ROOT), n))
    print('提醒：之后新增插件或改动 manifest.json，重跑本脚本刷新基线；未刷新的插件会被判 invalid 不加载（白名单确认制）。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
