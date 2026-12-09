# -*- coding: utf-8 -*-
"""v2_feed_c2 全面验收：纸健康+回查命中+qa可答+llm路上纸质量"""
import json, io, sys, os, random
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, r'E:\朱峰智能体无限\朱峰智能体无限_6.2.0\matrix')

p = r'E:\朱峰智能体无限\朱峰智能体无限_6.2.0\matrix\runs\v2_feed_c2'

# 1. 纸健康
pp = json.load(open(os.path.join(p, 'paper.json'), encoding='utf-8'))
rules = pp.get('rules', {})
print('== 1. paper.json 健康 ==')
print('rules:', len(rules), '| stats:', pp.get('stats'))
srcs = {}
for k, v in rules.items():
    s = (v.get('source') if isinstance(v, dict) else 'legacy') or 'legacy'
    srcs[s] = srcs.get(s, 0) + 1
print('来源分布:', srcs)
print('残留tmp:', [f for f in os.listdir(p) if f.endswith('.tmp')])

# 2. 纸回查（老三样+新样）
sys.path.insert(0, r'E:\朱峰智能体无限\朱峰智能体无限_6.2.0\matrix')
from paper import Paper
paper = Paper(os.path.join(p, 'paper.json'))
tests = ['批量删除文件夹中的图片', '整理下载文件夹', '什么是小红', '魔法师小明是谁',
         'ctypes.windll.user32 GetMessageW 缺少点号怎么办', '文件夹删除了吗?']
print('== 2. 纸回查 ==')
for t in tests:
    r = paper.lookup(t)
    print('  [%s] %s' % ('HIT' if r else 'MISS', t))

# 3. qa 可答抽查
qa = json.load(open(os.path.join(p, 'qa_hist.json'), encoding='utf-8'))
items = qa['items']
print('== 3. qa_hist ==')
print('count:', qa.get('count'), '| items:', len(items))
random.seed(42)
for it in random.sample(items, 5):
    r = paper.lookup(it['q'])
    print('  [%s] %s' % ('HIT' if r else 'MISS', it['q'][:50]))

# 4. llm 路上纸质量抽查（v2_llm_play 来源）
llm_rules = [(k, v) for k, v in rules.items() if isinstance(v, dict) and v.get('source') == 'v2_llm_play']
print('== 4. llm路上纸质量 ==')
print('v2_llm_play 规则数:', len(llm_rules))
for k, v in llm_rules[:3]:
    print('  Q:', k[:60])
    print('  A:', str(v.get('answer', ''))[:80])

# 5. 各文件完整性
sk = json.load(open(os.path.join(p, 'skills.json'), encoding='utf-8'))
print('== 5. 完整性 ==')
print('entity_index:', len(sk.get('entity_index', {})))
n = sum(1 for _ in open(os.path.join(p, 'ifes.jsonl'), encoding='utf-8'))
print('ifes 行数:', n)
print('reports:', sorted(f for f in os.listdir(p) if f.startswith('report')))
print('VERIFY DONE')
