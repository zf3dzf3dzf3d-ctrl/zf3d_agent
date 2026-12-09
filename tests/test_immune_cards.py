# -*- coding: utf-8 -*-
"""免疫卡自动命中引擎测试（零生产污染：ZF_IMMUNE_CARDS_DIR 指向临时卡库；
经 importlib 直接加载插件 main.py，不依赖插件内核运行时）"""
import os
import sys
import tempfile
import shutil
import importlib.util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_spec = importlib.util.spec_from_file_location(
    "immune_cards_engine",
    os.path.join(ROOT, "plugins", "tool.immune-cards", "main.py"))
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

match_cards = mod.match_cards
render_hits = mod.render_hits
load_cards = mod.load_cards

PASS = 0
FAIL = 0


def check(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('PASS %s' % name)
    else:
        FAIL += 1
        print('FAIL %s %s' % (name, detail))


def main():
    tmp = tempfile.mkdtemp(prefix='immune_test_')
    os.environ['ZF_IMMUNE_CARDS_DIR'] = tmp
    try:
        with open(os.path.join(tmp, '卡A-工具超时无响应.md'), 'w', encoding='utf-8') as f:
            f.write('# 免疫卡：工具超时无响应\n## 症状\n转圈无响应，不报错也不完成，超时不生效，卡死。\n'
                    '## 第一步检查\n用 py-spy dump 抓线程栈，拿到卡点栈帧之前禁止改任何代码。\n')
        with open(os.path.join(tmp, '卡B-SSE事件陷阱.md'), 'w', encoding='utf-8') as f:
            f.write('# 免疫卡：SSE命名事件陷阱\n## 症状\n前端收不到推送，SSE 事件没触发，daemon 吞异常。\n'
                    '## 第一步检查\n核对 SSE 事件名是否带命名前缀，查 daemon 日志。\n')
        with open(os.path.join(tmp, 'notmd.txt'), 'w', encoding='utf-8') as f:
            f.write('x')

        cards = load_cards()
        check('T1 卡库加载=2(忽略非md)', len(cards) == 2, 'got=%d' % len(cards))

        hits = match_cards('工具一直转圈卡死 不报错也不完成')
        check('T2 症状命中卡A', len(hits) >= 1 and '卡A' in hits[0]['card'], 'hits=%s' % [h['card'] for h in hits])
        check('T3 卡A第一步检查提取', 'py-spy' in (hits[0]['first_step'] if hits else ''), 'fs=%s' % (hits[0].get('first_step') if hits else None))

        hits2 = match_cards('前端收不到 SSE 推送事件')
        check('T4 症状命中卡B', len(hits2) >= 1 and '卡B' in hits2[0]['card'], 'hits=%s' % [h['card'] for h in hits2])

        hits3 = match_cards('今天中午吃什么饭比较好')
        check('T5 无关任务零误报', len(hits3) == 0, 'hits=%s' % [h['card'] for h in hits3])

        block = render_hits('工具一直转圈卡死 不报错也不完成')
        check('T6 渲染块含第一步检查', '第一步检查' in block and 'py-spy' in block, 'block=%s' % block[:120])

        check('T7 渲染无命中返回空串', render_hits('吃什么饭') == '')

        os.environ['ZF_IMMUNE_MATCH'] = '0'
        check('T8 开关关闭返回空', match_cards('工具转圈卡死') == [])
        del os.environ['ZF_IMMUNE_MATCH']

        os.environ['ZF_IMMUNE_CARDS_DIR'] = os.path.join(tmp, 'no_such_dir')
        check('T9 目录不存在安全降级', match_cards('工具转圈卡死') == [])
        del os.environ['ZF_IMMUNE_CARDS_DIR']
        os.environ['ZF_IMMUNE_CARDS_DIR'] = tmp

        check('T10 空文本安全', match_cards('') == [] and match_cards(None) == [])

        check('T11 limit=1 截断', len(match_cards('工具转圈卡死 SSE 推送', limit=1)) == 1)

        # 插件形态自证：setup 注册工具的 exec 链路（mock ctx）
        reg = {}

        class _Log:
            def info(self, m):
                pass

        class _Tools:
            def register(self, d):
                reg[d['name']] = d

        class _Ctx:
            log = _Log()
            tool = _Tools()

        mod.setup(_Ctx())
        check('T12a setup注册immune_card_match', 'immune_card_match' in reg)
        r = reg['immune_card_match']['exec']({'task_text': '工具一直转圈卡死', 'limit': 1})
        check('T12b 工具exec返回hits+render', r.get('ok') is True and len(r.get('hits', [])) >= 1 and '第一步检查' in r.get('render', ''), 'r=%s' % str(r)[:120])

        # 生产卡库真实命中（只读冒烟）
        del os.environ['ZF_IMMUNE_CARDS_DIR']
        real = load_cards()
        check('T13 生产卡库可加载(>=15张)', len(real) >= 15, 'got=%d' % len(real))
        if real:
            rh = match_cards('命令被出域闸门拦截 egress blocked')
            check('T14 生产卡真实命中出域闸卡', len(rh) >= 1 and any('出域' in h['card'] or 'egress' in h['card'].lower() for h in rh),
                  'hits=%s' % [h['card'] for h in rh])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop('ZF_IMMUNE_CARDS_DIR', None)

    print('RESULT PASS=%d FAIL=%d' % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
