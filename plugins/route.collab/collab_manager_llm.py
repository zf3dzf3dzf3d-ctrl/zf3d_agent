# -*- coding: utf-8 -*-
"""collab_manager_llm.py —— v44 P0② 中控总管 LLM（alpha 2026-12-01）
【v40 ⑦状态标注·bravo 2026-12-02 用户勾选「死代码收编」】前提复核修正：
本文件**不是死代码**——此前评估（基于 plugins/private/collab_manager.json enabled=false）
误把「功能开关关着」当「从未投产」。实查：main.py 三处 import + 专用 HTTP 路由
/api/plugin/collab/manager（query/toggle）均活着，只是默认关=用户显式开启才工作（设计红线）。
处置结论：**保留本文件**（有真实路由与调用链），开关维持默认关；如未来确认不再需要，
删除时须同步移除 main.py 三处 import 与 manager 路由（勿单删本文件留悬空引用）。

用户令「在中控引入 llm」：user_say 之后异步调 LLM 做拆单/派单建议+日报，
结果落组便签（组内所有 AI 下一轮 hear 自动可见），人保留终决权。

设计红线（不可违背）：
- LLM 只当参谋：无派活终决权、无高危放行权。产出永远标注「AI 建议·待人工拍板」，
  绝不直接调 say/inject/done/review 等任何有副作用的通道动作
- 唯一写动作 = 组便签一条 + manager_log 落盘（private/logs/collab_manager.log）
- 全异步：daemon 线程，失败静默降级（LLM 挂了绝不能影响 user_say 主流程毫秒级返回）
- 复用 swarm 成熟链路：model_config.load_models_config(include_key=True) 解密链 +
  dispatch_swarm._chat（重试/思考模型兜底/token 记账全继承）

路由（main.py 注册）：POST /api/plugin/collab/manager  {action, team, ...}
- action=query  → 读总管建议（同步函数，不触 LLM）
- action=toggle → 总管开关（写 private/collab_manager.json，默认关=用户显式开启才工作）
"""
import io
import json
import os
import re
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_PROJECT = os.path.dirname(_HERE)            # 项目根
_SERVER = os.path.join(_PROJECT, 'server')   # server/ 目录（import dispatch_swarm 需要）

CFG_PATH = os.path.join(_PROJECT, 'private', 'collab_manager.json')
LOG_PATH = os.path.join(_PROJECT, 'private', 'logs', 'collab_manager.log')
LOG_MAX = 300 * 1024  # 300KB 滚动

PROMPT_HEADER = (
    '你是「朱峰智能体」协作系统的中控总管参谋。用户刚在协作对话流发了一句话，'
    '请输出拆单/派单建议。硬性规则：'
    '1)只当参谋不决策——输出永远是建议，由人类用户最终拍板；'
    '2)不执行任何动作；3)输出 JSON：'
    '{"summary":"一句话总结","steps":[{"who":"建议承接的协作师代号或 new","what":"做什么",'
    '"why":"为什么"}],"risk":"none|need_human"}。'
    '4)【v51 派单质量】修复/改造类任务的 what 字段必须含两点：'
    '①验收方式（跑什么命令、怎么确认做对了，如 py_compile / collab(action=verify)）；'
    '②可复用的既有正确范式——若仓库已有同类正确修法，注明「照抄范式:文件:行号」，'
    '禁止重新发明修法（实证：同一漏洞 write 车道修对、replace 车道修成死代码，根因即无范式引用）。'
    '其中 who="new" 表示建议开新窗/新席；若用户消息只是闲聊或指令明确无需拆单，'
    'steps 返回空数组。'
)

# 开关与档位（默认关：用户在面板显式开启才工作）
_state_lock = threading.Lock()
_state = {'enabled': False, 'model': '', 'last_run': 0,
          'ok_count': 0, 'err_count': 0, 'advice': {}}


def _log_line(line):
    """滚动日志：超 300KB 转 .1。绝不抛。【v52.1 前移·charlie】_load_state 导入期
    即调用，异常日志依赖本函数，必须先于 _load_state/_save_state 定义。"""
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)  # 【v52.1·charlie】目录缺失时观测日志会被静默吞掉
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX:
            try:
                os.replace(LOG_PATH, LOG_PATH + '.1')
            except Exception:
                pass
        with io.open(LOG_PATH, 'a', encoding='utf-8') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + line + '\n')
    except Exception:
        pass


def _load_state():
    try:
        d = json.load(io.open(CFG_PATH, encoding='utf-8'))
        if isinstance(d, dict):
            _state.update({k: v for k, v in d.items() if k in _state})
    except Exception as e:
        # 【v52.1 观测性·charlie】状态文件损坏/不可读不再静默重置（原 pass 零痕迹，
        # 排障时无法区分「用户没配」与「配置损坏被丢弃」）
        _log_line('ERR _load_state: %s: %s' % (type(e).__name__, e))


_load_state()


def _save_state():
    try:
        os.makedirs(os.path.dirname(CFG_PATH), exist_ok=True)
        io.open(CFG_PATH, 'w', encoding='utf-8').write(
            json.dumps(_state, ensure_ascii=False, indent=1))
    except Exception as e:
        # 【v52.1 观测性·charlie】状态保存失败不再零痕迹（原 pass：开关状态/
        # ok_count 等悄悄不落盘，重启后无声回滚）
        _log_line('ERR _save_state: %s: %s' % (type(e).__name__, e))


def manager_enabled():
    return bool(_state.get('enabled'))


def manager_model():
    return str(_state.get('model') or '')


def _to_bool(v):
    if isinstance(v, bool):
        return v
    try:
        return bool(int(v))
    except (TypeError, ValueError):
        return bool(v)


def manager_query(team_id):
    """读总管建议：返回 {ok, enabled, advice, model}。纯读，不触 LLM。"""
    with _state_lock:
        a = (_state.get('advice') or {}).get(team_id)
    return {'ok': True, 'enabled': manager_enabled(),
            'advice': a, 'model': manager_model()}


def manager_toggle(enabled=None, model=None):
    """总管开关（用户拍板权）：enabled=None 表示翻转。"""
    with _state_lock:
        if enabled is None:
            enabled = not manager_enabled()
        _state['enabled'] = _to_bool(enabled)
        if model:
            _state['model'] = str(model)
        _save_state()
    return {'ok': True, 'enabled': manager_enabled(), 'model': manager_model()}


def advise_async(team_id, user_text, note_fn=None):
    """user_say 后异步触发总管拆单。note_fn(text)->None 可选（发组便签，
    由 main.py 注入 collab_channel.note——普通便签不占钉区 ≤5 槽）。

    线程内全 try 包裹：LLM 调用失败=本功能失败，绝不影响 user_say 主流程。
    """
    if not manager_enabled():
        return False
    th = threading.Thread(target=_worker, args=(team_id, user_text, note_fn),
                          name='collab-manager', daemon=True)
    with _workers_lock:
        _workers.add(th)
    th.start()
    return True


_workers = set()
_workers_lock = threading.Lock()


def _worker(team_id, user_text, note_fn):
    try:
        t0 = time.time()
        model = _resolve()
        if not model:
            _log_line('SKIP no-model team=%s' % team_id)
            return
        prompt = PROMPT_HEADER + '\n用户消息：' + str(user_text)[:2000]
        answer = _llm_chat(model, prompt)
        advice = _parse_advice(answer)
        if advice is None:
            with _state_lock:
                _state['err_count'] = int(_state.get('err_count', 0)) + 1
                _save_state()
            _log_line('ERR parse-fail team=%s ans=%s' % (team_id, str(answer)[:200]))
            return
        advice['ts'] = time.time()
        advice['ts_str'] = time.strftime('%H:%M:%S')
        advice['model'] = model.get('name', '')
        advice['note'] = 'AI 建议·待人工拍板'
        with _state_lock:
            _state.setdefault('advice', {})[team_id] = advice
            _state['ok_count'] = int(_state.get('ok_count', 0)) + 1
            _state['last_run'] = advice['ts']
            _save_state()
        _log_line('OK team=%s steps=%d dt=%.1fs model=%s'
                  % (team_id, len(advice.get('steps') or []), time.time() - t0,
                     model.get('name', '')))
        if note_fn:
            try:
                note_fn(_advice_text(advice))
            except Exception as e:
                # 【v52.1 观测性·charlie】总管建议已产出但投递进组失败——
                # 原静默 pass 会让「建议消失」无任何痕迹
                _log_line('WARN note_fn 送达失败(总管便签未投递): %s: %s'
                          % (type(e).__name__, e))
    except Exception as e:
        try:
            with _state_lock:
                _state['err_count'] = int(_state.get('err_count', 0)) + 1
                _save_state()
            _log_line('ERR team=%s %s: %s' % (team_id, type(e).__name__, e))
        except Exception:
            pass
    finally:
        # 【v44.1 找茬修复 BUG-4·alpha 2026-12-01】完工线程必须退出 _workers：
        # 原 only-add-never-remove，完工线程对象滞留集合无限累积（慢泄漏）。
        # 锁纪律：_workers_lock 短临界区、无嵌套，finally 单独 acquire 无重入风险。
        try:
            with _workers_lock:
                _workers.discard(threading.current_thread())
        except Exception:
            pass


def _resolve():
    """复用 swarm 模型解析（含 DPAPI 解密链）。server 不在 path 时补。"""
    try:
        import sys
        if _SERVER not in sys.path:
            sys.path.insert(0, _SERVER)
        import dispatch_swarm as ds
        return ds._resolve_model(manager_model() or None)
    except Exception as e:
        _log_line('RESOLVE-ERR %s: %s' % (type(e).__name__, e))
        return None


def _llm_chat(model, prompt):
    import dispatch_swarm as ds
    return ds._chat(model, [{'role': 'user', 'content': prompt}],
                    timeout=60, max_tokens=1024, temperature=0.2, retry=1)


def _parse_advice(text):
    """从 LLM 回复提取 JSON。失败返回 None。"""
    try:
        m = re.search(r'\{.*\}', str(text or ''), re.S)
        if not m:
            return None
        d = json.loads(m.group(0))
        if not isinstance(d, dict):
            return None
        steps = []
        for s in (d.get('steps') or [])[:8]:
            steps.append({'who': str(s.get('who') or '')[:40],
                          'what': str(s.get('what') or '')[:300],
                          'why': str(s.get('why') or '')[:200]})
        return {'summary': str(d.get('summary') or '')[:300],
                'steps': steps, 'risk': str(d.get('risk') or 'none')[:20]}
    except Exception:
        return None


def _advice_text(advice):
    """建议转组便签文本（≤300 字，防止刷屏）。"""
    lines = ['🤖 总管建议（AI 建议·待人工拍板）：%s' % (advice.get('summary') or '')]
    for i, s in enumerate((advice.get('steps') or [])[:5], 1):
        lines.append('%d. %s → %s' % (i, s.get('who') or '?', s.get('what') or ''))
    if advice.get('risk') == 'need_human':
        lines.append('⚠️ 总管判定需人工拍板后执行')
    return '\n'.join(lines)[:300]


def manager_daily_report(team_id, stats):
    """P0 范围从简：总管开着时基于组统计生成 ≤300 字日报文本（同步短调用 60s 超时）。
    由 main.py collect 路由在返回前调用，文本作为 r.report 字段透出，不落便签不落盘。"""
    if not manager_enabled():
        return None
    try:
        model = _resolve()
        if not model:
            return None
        prompt = ('你是协作系统总管。根据以下组内统计生成不超过150字日报，'
                  '只输出日报正文。统计：' + json.dumps(stats, ensure_ascii=False)[:1500])
        answer = _llm_chat(model, prompt)
        return (answer or '').strip()[:300]
    except Exception:
        return None
