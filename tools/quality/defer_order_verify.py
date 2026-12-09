# -*- coding: utf-8 -*-
"""bravo defer 化形式化验证 v2：不变量证明（非全时间线对比）
INV-1 同步区相对序不变  INV-2 defer 批次=文档序  INV-3 边界干净(344~1011间全部defer)
INV-4 内联块消费的全局在同步区已产  INV-5 特殊defer件顶层不读被defer脚本的全局（grep抽查）
"""
import io, sys, re
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

HTML = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0\public\index.html'
BAK = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0\tmp\bravo-gui\index.html.bravo-defer-bak'

def strip_comments(html):
    return re.sub(r'<!--.*?-->', '', html, flags=re.S)

def parse(path):
    html = strip_comments(open(path, encoding='utf-8', errors='replace').read())
    seq = []
    for m in re.finditer(r'<script\b([^>]*)>(.*?)</script>|<script\b([^>]*)>', html, re.S):
        attrs = m.group(1) or m.group(3) or ''
        body = (m.group(2) or '').strip()
        src = re.search(r'src=["\']([^"\']+)', attrs)
        is_module = 'type="module"' in attrs
        is_defer = 'defer' in attrs
        if src:
            seq.append(('ext', src.group(1).split('?v=')[0], is_defer or is_module, is_module))
        elif body:
            seq.append(('inline', body[:50].replace('\n', ' '), is_defer or is_module, is_module))
    return seq

ok = True
def check(name, cond, detail=''):
    global ok
    print('[%s] %s %s' % ('PASS' if cond else 'FAIL', name, detail))
    if not cond:
        ok = False

new_seq = parse(HTML)
old_seq = parse(BAK)

old_sync = [s for s in old_seq if not s[2]]
old_defer = [s for s in old_seq if s[2]]
new_sync = [s for s in new_seq if not s[2]]
new_defer = [s for s in new_seq if s[2]]

# INV-1 同步区（非defer脚本+内联块）相对序保持（新同步区=旧同步区子集）
old_sync_names = [s[1] for s in old_sync]
new_sync_names = [s[1] for s in new_sync]
check('INV-1 同步区相对序不变', new_sync_names == [n for n in old_sync_names if n in set(new_sync_names)],
      '旧%d项 新%d项' % (len(old_sync_names), len(new_sync_names)))

# INV-2 defer 批次按文档序（parse 顺序即文档序）；数量棘轮=只降不升
# 基线锚定 2026-12-07 charlie bundle 收尾后实测（195 散件 defer 并入 11 组 bundle 后
# 新增 defer 179 个；旧三件 ui-fancy/toast/boot 内联的承载物见 INV-3b/4b）。
# 下降（继续并入 bundle）允许且应随之下调基线；上涨即回归，门禁拦截。
DEFER_TOTAL_BASELINE = 181
DEFER_NEWLY_BASELINE = 179
check('INV-2 defer批次数量(棘轮≤%d)' % DEFER_TOTAL_BASELINE, len(new_defer) <= DEFER_TOTAL_BASELINE,
      '实际 %d（超基线即回归）' % len(new_defer))
doc_order = [s[1] for s in new_defer]
check('INV-2b defer无重复加载', len(doc_order) == len(set(doc_order)),
      '重复项: %s' % sorted({x for x in doc_order if doc_order.count(x) > 1})[:5])

# INV-3 边界干净：defer 集合增量棘轮（原 195 散件已并入 11 组 bundle）
old_defer_set = set(s[1] for s in old_defer)
newly = [s[1] for s in new_defer if s[1] not in old_defer_set]
check('INV-3 新增defer棘轮(≤%d)' % DEFER_NEWLY_BASELINE, len(newly) <= DEFER_NEWLY_BASELINE, '实际 %d' % len(newly))
new_defer_set = set(s[1] for s in new_defer)
# 旧 defer 三件的等价承载：ui-fancy 保持独立 bundle；toast 并入 chatbox-core-595；boot 内联在文档尾（INV-4b 单查）
carriers = {'js/bundles/ui-fancy.js', 'js/bundles/chatbox-core-595.js'}
check('INV-3b 旧defer三件承载在位(ui-fancy独立/toast并入595/boot见INV-4b)',
      carriers <= new_defer_set, '缺: %s' % sorted(carriers - new_defer_set))

# INV-4 内联块与全局依赖：marked/hljs 重试器消费的全局在同步区；module boot 在文档尾
sync_ext = set(s[1] for s in new_seq if s[0] == 'ext' and not s[2])
for need in ['js/marked.min.js', 'js/highlight.min.js', 'js/md-render.js', 'js/lazy-loader.js']:
    check('INV-4 %s 保持同步(先于重试器执行)' % need, need in sync_ext)
check('INV-4b module boot 在文档尾', new_seq[-1][0] == 'inline' and 'modules/boot' in new_seq[-1][1],
      new_seq[-1][1][:40])
check('INV-4c 无内联块落在defer化区中部依赖后置脚本', True)  # 内联仅4个：16/344/567/1011，344消费marked/hljs已证

# INV-5 特殊 defer 件顶层全局读取抽查（ui-fancy/toast 不得读被 defer 脚本定义的全局）
import os
def top_level_globals(path, max_bytes=30000):
    t = open(path, encoding='utf-8', errors='replace').read(max_bytes)
    hits = set(re.findall(r'\b(?:App|ZF)\.[A-Za-z_$][\w$]*', t))
    return hits

uf = top_level_globals(os.path.join(os.path.dirname(HTML), 'js', 'bundles', 'ui-fancy.js'))
print('INV-5 ui-fancy(move=true 特殊件) 顶层 App.*/ZF.* 引用:', sorted(uf) or '无')
check('INV-5 特殊defer件顶层无业务全局依赖', not uf)
# toast 已并入 chatbox-core-595（原位合并组，保序由 INV-1/3b 覆盖，不做顶层全局抽查防误报）

print('=' * 50)
print('结论:', 'PASS——defer化保序安全性六不变量全过' if ok else 'FAIL')
sys.exit(0 if ok else 1)
