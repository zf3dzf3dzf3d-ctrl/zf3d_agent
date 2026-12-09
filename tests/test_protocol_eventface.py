# -*- coding: utf-8 -*-
"""
test_protocol_eventface.py — 协议攻坚 §11/§12 事件面测试（bravo 2026-12-06）
覆盖：事件总线 payload 模型族、ui_sync 消息模型（from 别名）、宽进便捷门、
协议版本 semver 次版本兼容承诺、event_bus.publish 边界观测接线、
ui_sync.broadcast 边界观测接线。零第三方依赖（pydantic 缺失时断言降级直通）。
"""
import io
import json
import os
import sys
import tempfile
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))

import protocol_schemas as ps

PASS = []
FAIL = []


def check(name, cond, detail=''):
    (PASS if cond else FAIL).append((name, detail))
    print('%s %s%s' % ('PASS' if cond else 'FAIL', name, (' :: ' + detail) if detail and not cond else ''))


# ---------- §11 事件总线 payload 模型族 ----------
m = ps.validate('bus_alert', {'crew_id': 'c1', 'slice_id': 's9', 'msg': '重派超限', 'extra_field': 'xx'})
check('S11 alert 正常载荷过闸', getattr(m, 'crew_id', None) == 'c1')
check('S11 alert extra 字段保留（PreserveModel）', ps.dump('bus_alert', m).get('extra_field') == 'xx',
      str(ps.dump('bus_alert', m)))
try:
    ps.validate('bus_alert', {'msg': ''})  # msg 空必拒
    check('S11 alert 空 msg 拒收', False, '空 msg 竟然过闸')
except ps.SchemaViolation as e:
    check('S11 alert 空 msg 拒收', any('msg' in x.get('loc', '') for x in e.errors), str(e.errors))
try:
    ps.validate('bus_task_ready', {'crew_id': 'c', 'slice_id': 's'})  # model 缺省可过
    check('S11 task.ready model 可缺省', True)
except ps.SchemaViolation:
    check('S11 task.ready model 可缺省', False)
check('S11 五类 bus_* kind 全注册',
      all(k in ps.MODELS for k in ('bus_task_ready', 'bus_file_lock_released', 'bus_window_state',
                                   'bus_alert', 'bus_os_event')))
check('S11 JSON Schema 可导出（单一真源）',
      'properties' in ps.json_schema('bus_alert') and '$id' in ps.json_schema('bus_alert'))

# ---------- §12 ui_sync 消息模型 ----------
m = ps.validate('ui_sync_message', {'type': 'db:changed', 'key': '', 'data': {}, 'from': 'cidA', 'ts': 1.0})
check('S12 from 别名承接 wire 格式', getattr(m, 'sender', None) == 'cidA')
check('S12 populate_by_name 双向', ps.validate('ui_sync_message',
      {'type': 'chat', 'sender': 'cidB', 'ts': 0}).sender == 'cidB')
check('S12 extra 字段忽略不报错', ps.validate('ui_sync_message',
      {'type': 'chat', 'ts': 0, '_debug': 'zzz'}) is not None)
try:
    ps.validate('ui_sync_message', {'type': 'bad type!@', 'ts': 0})
    check('S12 非法 type 拒收', False)
except ps.SchemaViolation:
    check('S12 非法 type 拒收', True)
try:
    ps.validate('ui_sync_message', {'type': 'chat'})  # ts 必填
    check('S12 缺 ts 拒收', False)
except ps.SchemaViolation:
    check('S12 缺 ts 拒收', True)
check('S12 welcome 帧模型可用', ps.validate('ui_sync_welcome',
      {'type': 'connected', 'message': 'ok', 'clientId': 'c1'}).clientId == 'c1')

# ---------- 宽进便捷门（观测不阻断契约） ----------
check('LAX 正常 alert 零告警', ps.validate_bus_event_lax('alert', {'crew_id': 'c', 'slice_id': 's', 'msg': 'x'}) == [])
check('LAX 坏 alert 有告警但不抛', len(ps.validate_bus_event_lax('alert', {'msg': ''})) >= 1)
check('LAX 未注册类型直通零告警（白名单归 event_bus）',
      ps.validate_bus_event_lax('nonexistent.type', {}) == [])
check('LAX 非字典 payload 告警不抛', len(ps.validate_bus_event_lax('alert', 'str!')) == 1)
check('LAX ui_sync 门', ps.validate_ui_sync_message_lax(
    {'type': 'panel', 'key': 'k', 'data': {}, 'from': 'c', 'ts': 2.0}) == [])

# ---------- 协议版本 semver 承诺 ----------
check('VER 1.1.0 次版本位（向后兼容）', ps.ZF_PROTOCOL_VERSION == '1.1.0')
ok, why = ps.check_version_compatibility('1.0.0')
check('VER 1.0.0 客户端兼容 1.1.0 服务端', ok, why)
mm = ps.parse_semver(ps.ZF_PROTOCOL_VERSION)
check('VER parse_semver', mm == (1, 1, 0))

# ---------- event_bus.publish 接线（观测不阻断） ----------
tmpd = tempfile.mkdtemp()
os.environ['ZF_EVENTBUS_TEST'] = '1'
import importlib
eb = importlib.import_module('engines.common.event_bus')
eb._JOURNAL = os.path.join(tmpd, 'evtest.jsonl')
eb._CURSOR = os.path.join(tmpd, 'evcur.json')
r1 = eb.publish('alert', {'crew_id': 'c1', 'slice_id': 's1', 'msg': 'ok事件'})
check('EB 正常事件落盘', r1 is True)
line = io.open(eb._JOURNAL, encoding='utf-8').read().strip().splitlines()[-1]
ev = json.loads(line)
check('EB 盖 protocol_version 章', ev.get('protocol_version') == '1.1.0', str(ev))
check('EB 正常事件无 schema_warn', 'schema_warn' not in ev)
r2 = eb.publish('alert', {'msg': ''})  # 坏载荷：必须仍落盘（观测不阻断）
check('EB 坏载荷仍发布（零阻断契约）', r2 is True)
ev2 = json.loads(io.open(eb._JOURNAL, encoding='utf-8').read().strip().splitlines()[-1])
check('EB 坏载荷带 schema_warn 留痕', bool(ev2.get('schema_warn')) and 'msg' in ev2['schema_warn'], str(ev2))
check('EB 坏载荷也盖版本章', ev2.get('protocol_version') == '1.1.0')
# schema 库缺失降级：monkeypatch 便捷门抛错，publish 必须照常成功
_orig = ps.validate_bus_event_lax
ps.validate_bus_event_lax = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('schema lib gone'))
r3 = eb.publish('alert', {'crew_id': 'c', 'slice_id': 's', 'msg': 'degrade'})
ps.validate_bus_event_lax = _orig
check('EB schema 库故障时发布不受影响', r3 is True)

# ---------- ui_sync.broadcast 接线 ----------
import ui_sync
ui_sync._clients[:] = []  # 清空客户端：广播只走校验段不发送
sent = {}


def _fake_send(wfile, payload):
    sent['last'] = payload
    return True


ui_sync._send_sse = _fake_send


class _W:
    pass


ui_sync._clients[:] = [{'wfile': _W(), 'cid': 'peerX', 't': 1.0}]
ui_sync.broadcast('chat', key='k1', data={'txt': 'hi'}, cid='meY')
pl = sent.get('last') or {}
check('UIS 正常广播帧', pl.get('type') == 'chat' and pl.get('from') == 'meY')
check('UIS 盖 protocol_version 章', pl.get('protocol_version') == '1.1.0', str(pl))
check('UIS 正常帧无 schema_warn', 'schema_warn' not in pl)
ui_sync._last_emit.clear()
ui_sync.broadcast('bad type!@', key='', data=None, cid='meY')  # 坏 type：不拒发
pl2 = sent.get('last') or {}
check('UIS 坏 type 仍广播（尽力而为通道）', pl2.get('type') == 'bad type!@')
check('UIS 坏帧带 schema_warn 留痕', bool(pl2.get('schema_warn')), str(pl2))
# 防锁死回归：broadcast 内不再持锁做校验（校验段在锁外）——用并发压力粗验
errs = []


def _worker():
    try:
        for i in range(30):
            ui_sync._last_emit.clear()
            ui_sync.broadcast('chat', key=str(i), data={}, cid='stress')
    except Exception as ex:
        errs.append(ex)


ts = [threading.Thread(target=_worker) for _ in range(4)]
[t.start() for t in ts]
[t.join() for t in ts]
check('UIS 并发 120 次广播零异常', not errs, str(errs[:2]))

print('\n===== %d PASS / %d FAIL =====' % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
