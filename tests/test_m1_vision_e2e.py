# -*- coding: utf-8 -*-
"""M1 视觉通道 E2E 验证（第8组 · alpha 2026-12-06）
覆盖：视觉闸四路径 × adapter 修复点 × 端到端 payload 形状断言"""
import io
import sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, 'server/engines/common')
sys.path.insert(0, 'server/engines')
sys.path.append('server')
import os
import json
import tempfile

import agent_loop
import vision_channel as vc
import anthropic_adapter as aa

fails = []


def check(name, cond, extra=''):
    print(('PASS' if cond else 'FAIL'), name, extra if not cond else '')
    if not cond:
        fails.append(name)


# ---------- 准备：临时图片 ----------
tmpd = tempfile.mkdtemp(prefix='vc_e2e_')
p1 = os.path.join(tmpd, 'shot.png')
open(p1, 'wb').write(b'\x89PNG\r\n\x1a\n' + b'A' * 300)

# ---------- A. 视觉闸：OpenAI 线 / 视觉模型 ----------
ctx = {'target_url': 'https://api.openai.com/v1/chat/completions',
       'model_cfg': {'model': 'gpt-4o'}}
payload = {'model': 'gpt-4o', 'messages': [
    {'role': 'user', 'content': '截图看看'},
    {'role': 'assistant', 'content': None, 'tool_calls': [
        {'id': 'c1', 'type': 'function',
         'function': {'name': 'browser_control', 'arguments': '{}'}}]},
    {'role': 'tool', 'tool_call_id': 'c1', 'content': '截图完成', 'images': [p1]},
]}
agent_loop._vision_collect_and_gates(ctx, payload)
m_tool = payload['messages'][2]
m_inj = payload['messages'][3]
check('A1 openai线 注入user图消息', m_inj['role'] == 'user' and isinstance(m_inj['content'], list)
      and any(x.get('type') == 'image_url' for x in m_inj['content']))
check('A2 openai线 dataURL media 正确',
      m_inj['content'][1]['image_url']['url'].startswith('data:image/png;base64,'))
check('A3 tool.images 清除', not m_tool.get('images'))
check('A4 注痕可见 [vision]', '[vision]' in m_tool['content'])
check('A5 ctx 无 pending（openai线不入 pending）', 'vision_pending_images' not in ctx)

# ---------- B. 视觉闸：Anthropic 线 / 视觉模型 ----------
ctx2 = {'target_url': 'https://api.anthropic.com/v1/messages', 'model_cfg': {'model': 'claude-sonnet-4-5'}}
payload2 = {'model': 'claude-sonnet-4-5', 'messages': [
    {'role': 'user', 'content': '截图看看'},
    {'role': 'assistant', 'content': None, 'tool_calls': [
        {'id': 'c1', 'type': 'function',
         'function': {'name': 'x', 'arguments': '{}'}}]},
    {'role': 'tool', 'tool_call_id': 'c1', 'content': '截图完成', 'images': ['https://e.com/a.png']},
]}
agent_loop._vision_collect_and_gates(ctx2, payload2)
check('B1 anthropic线 pending 收集', len(ctx2.get('vision_pending_images', [])) == 1)
check('B2 pending 条目 kind=url', ctx2['vision_pending_images'][0]['kind'] == 'url')
check('B3 注痕可见', '[vision]' in payload2['messages'][2]['content'])

# ---------- C. 视觉闸：无视觉模型 → 占位降级 ----------
ctx3 = {'target_url': 'https://api.openai.com/v1/chat/completions',
        'model_cfg': {'model': 'deepseek-chat'}}
payload3 = {'model': 'deepseek-chat', 'messages': [
    {'role': 'tool', 'tool_call_id': 'c1', 'content': 'ok', 'images': [p1]},
]}
agent_loop._vision_collect_and_gates(ctx3, payload3)
c3 = str(payload3['messages'][0]['content'])
check('C1 无视觉模型占位可见', '图片占位' in c3 and 'deepseek-chat' in c3)
check('C2 无注入消息', len(payload3['messages']) == 1)

# ---------- D. 视觉闸：解析失败可见 ----------
payload4 = {'model': 'gpt-4o', 'messages': [
    {'role': 'tool', 'tool_call_id': 'c1', 'content': 'ok', 'images': ['/not/exist/x.png']},
]}
ctx4 = {'target_url': 'https://api.openai.com/v1', 'model_cfg': {'model': 'gpt-4o'}}
agent_loop._vision_collect_and_gates(ctx4, payload4)
c4 = str(payload4['messages'][0]['content'])
check('D1 坏路径错误可见', '[vision-error]' in c4)
check('D2 不产生注入', len(payload4['messages']) == 1)

# ---------- E. adapter：user image_url 解析失败 → 占位（吞图修复回归） ----------
blocks = aa._cc_content_to_anth([{'type': 'image_url', 'image_url': {'url': 'data:image/png'}}])
check('E1 残缺 dataURL 不静默', len(blocks) == 1 and blocks[0]['type'] == 'text'
      and '图片占位' in blocks[0]['text'])
blocks = aa._cc_content_to_anth([{'type': 'image_url', 'image_url': {'url': 'data:image/xxx;base64,AA'}}])
check('E2 坏 mime 不静默', blocks[0]['type'] == 'text' and '图片占位' in blocks[0]['text'])
ok_data = aa._cc_content_to_anth([{'type': 'image_url',
                                   'image_url': {'url': 'data:image/png;base64,QUJD'}}])
check('E3 正常图块转换', ok_data and ok_data[0]['type'] == 'image'
      and ok_data[0]['source']['type'] == 'base64')
check('E4 正常转换零占位', len(ok_data) == 1)
ok_url = aa._cc_content_to_anth([{'type': 'image_url', 'image_url': {'url': 'https://x.com/a.png'}}])
check('E5 http 图 url source', ok_url[0]['source']['type'] == 'url')

# ---------- F. adapter tool_result images 直通 ----------
req = aa.to_anthropic_request({'model': 'claude-sonnet-4-5', 'messages': [
    {'role': 'user', 'content': 'hi'},
    {'role': 'assistant', 'tool_calls': [
        {'id': 'c1', 'type': 'function', 'function': {'name': 'x', 'arguments': '{}'}}]},
    {'role': 'tool', 'tool_call_id': 'c1', 'content': '截图', 'images': [p1]},
]})
tr = req['messages'][-1]['content'][0]
check('F1 tool_result 类型', tr['type'] == 'tool_result')
blocks_f = tr['content']
check('F2 text+image 混合块', any(b.get('type') == 'image' for b in blocks_f)
      and any(b.get('type') == 'text' for b in blocks_f))
imgblk = [b for b in blocks_f if b.get('type') == 'image'][0]
check('F3 base64 media_type 正确', imgblk['source']['media_type'] == 'image/png'
      and imgblk['source']['data'].startswith('iV'))
check('F4 tool_use_id 保留', tr['tool_use_id'] == 'c1')

# ---------- G. adapter tool_result + 视觉闸全链路（anthropic 线） ----------
ctx5 = {'target_url': 'https://api.anthropic.com/v1/messages', 'model_cfg': {'model': 'claude-sonnet-4-5'}}
payload5 = {'model': 'claude-sonnet-4-5', 'messages': [
    {'role': 'user', 'content': '看图'},
    {'role': 'assistant', 'tool_calls': [
        {'id': 'c9', 'type': 'function', 'function': {'name': 'shot', 'arguments': '{}'}}]},
    {'role': 'tool', 'tool_call_id': 'c9', 'content': '截图', 'images': [p1]},
]}
agent_loop._vision_collect_and_gates(ctx5, payload5)
req2 = aa.to_anthropic_request(payload5, ctx5)
tr2 = req2['messages'][-1]['content'][0]
blocks2 = tr2['content']
check('G1 全链路 tool_result 带图', any(b.get('type') == 'image' for b in blocks2))

print()
print('RESULT:', 'ALL PASS' if not fails else ('FAILS: %s' % fails))
sys.exit(0 if not fails else 1)
