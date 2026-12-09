# -*- coding: utf-8 -*-
"""pre-commit 第7棒：版本一致性棘轮（D8 版本漂移防回潮闸，2026-12-06 alpha）。

真源：private/version.json（server/config.py _load_version 加载 → /api/version）
  → server/config.py VERSION 读取
  → 前端 app-version.js 统一拉取 /api/version 回写 window.APP_VERSION / App.version

本棒校验（只拦新增漂移，不追历史债）：
  1. 真源文件存在且 version 字段可解析；
  2. server/config.py 的 VERSION 引用未被删除（防真源链断裂）；
  3. 前端 JS 不得新增裸硬编码版本字面量（\d+\.\d+\.\d+）——白名单：
     - app.js 兜底行（真源拉取失败时的唯一合法兜底）
     - 注释行（【修复 x.y.z】/【D8 版本统一】等留痕注释）
     - docs/历史文档、._pth/版本化目录名等非运行时代码
扫描范围：public/js/*.js 运行时代码（排除 bundles/ 生成物、注释行）。
退出码：0=通过 1=发现新增漂移（拦截提交）。
"""
import io
import json
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VERSION_JSON = os.path.join(ROOT, 'private', 'version.json')
CONFIG_PY = os.path.join(ROOT, 'server', 'config.py')
SCAN_DIR = os.path.join(ROOT, 'public', 'js')
# 版本语义精确匹配（防误伤 SVG viewBox/CDN 包版本/宽度数值）：
#   ① version 键赋值：version: '6.3.0' / version = "5.0.5"
#   ② 独立版本字符串字面量：'6.3.0' / "v6.3.0"（引号内仅版本号本体）
VER_ASSIGN_PAT = re.compile(r'version\s*[:=]\s*[\'"][\w]*\d+\.\d+\.\d+[\'"]', re.IGNORECASE)
VER_LITERAL_PAT = re.compile(r'[\'"]v?\d+\.\d+\.\d+[\'"]')

# 合法兜底白名单：允许带字面量的（文件名, 行特征子串）
WHITELIST = [
    ('app.js', "window.APP_VERSION ||"),          # 唯一合法兜底（真源拉取失败时）
    ('app-version.js', '统一从 /api/version'),     # 真源机制注释
    ('panel-docs-sync.js', '版本变化-'),           # 历史文档路径兜底（后端会覆盖）
    ('inline-lazy-scripts.js', 'DOMPurify'),      # CDN 包钉版（第三方组件版本，非产品版本）
    ('kg-data.js', "version: '1.0.0'"),           # 知识图谱插件自版本（组件级，非产品版本）
    ('kg-extract.js', "version: '1.0.0'"),        # 同上
    ('zf-color-slider-select.js', "version: '1.0.0'"),  # 色彩滑杆组件自版本（组件级）
]
# 第三方 vendored 库（内部版本字符串属库自身，不可改动，升级时整体替换）
VENDOR_PAT = re.compile(r'(^|/)(vendor/|[^/]*\.min\.js$)')


def load_truth():
    if not os.path.isfile(VERSION_JSON):
        return None, '[FAIL] 真源 private/version.json 缺失'
    try:
        with open(VERSION_JSON, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return None, '[FAIL] 真源 private/version.json 解析失败: %s' % e
    v = data.get('version') if isinstance(data, dict) else None
    if not v or not isinstance(v, str):
        return None, '[FAIL] 真源 private/version.json 缺 version 字符串字段'
    return v, None


def check_config_link():
    if not os.path.isfile(CONFIG_PY):
        return '[FAIL] server/config.py 不存在（版本真源链断裂）'
    with open(CONFIG_PY, encoding='utf-8', errors='ignore') as f:
        src = f.read()
    if 'VERSION' not in src or 'version.json' not in src:
        return '[FAIL] server/config.py 不再引用 version.json/VERSION（版本真源链断裂）'
    return None


def is_comment_line(line):
    s = line.strip()
    return s.startswith('//') or s.startswith('/*') or s.startswith('*')


def check_frontend_literals():
    offenders = []
    for dp, dns, fns in os.walk(SCAN_DIR):
        dns[:] = [d for d in dns if d not in ('node_modules', 'bundles')]
        for fn in fns:
            if not fn.endswith('.js'):
                continue
            path = os.path.join(dp, fn)
            rel = os.path.relpath(path, ROOT).replace('\\', '/')
            base = os.path.basename(path)
            rel_norm = rel.replace('\\', '/')
            if VENDOR_PAT.search('/' + rel_norm.split('public/js/')[-1]):
                continue  # vendored 第三方库跳过
            try:
                with open(path, encoding='utf-8', errors='ignore') as f:
                    lines = f.readlines()
            except OSError:
                continue
            for i, line in enumerate(lines, 1):
                if is_comment_line(line):
                    continue
                if VER_ASSIGN_PAT.search(line) or VER_LITERAL_PAT.search(line):
                    # 白名单：合法兜底行
                    if any(base == wb and key in line for wb, key in WHITELIST):
                        continue
                    offenders.append('%s L%d: %s' % (rel, i, line.strip()[:100]))
    return offenders


def main():
    # 1. 真源存在性
    truth, err = load_truth()
    if err:
        print(err)
        return 1
    # 2. server 链路完整性
    err = check_config_link()
    if err:
        print(err)
        return 1
    # 3. 前端裸字面量棘轮（发现即拦——历史债已在本轮 D8 清理）
    offenders = check_frontend_literals()
    if offenders:
        print('[FAIL] pre-commit 第7棒：public/js 发现裸硬编码版本字面量 %d 处（版本漂移防回潮闸）' % len(offenders))
        for o in offenders[:20]:
            print('   ', o)
        print('   修法：版本号一律走 /api/version 真源（app-version.js 机制），'
              '勿在前端 JS 写裸字面量；历史留痕请放注释行。')
        return 1
    print('[PASS] 版本一致性棘轮：真源 private/version.json=%s，链路完整，前端零新增裸字面量' % truth)
    return 0


if __name__ == '__main__':
    sys.exit(main())
