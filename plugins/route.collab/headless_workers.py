# -*- coding: utf-8 -*-
"""
headless_workers.py - i内核真后台·无头协作师引擎（阶段一核心增量）
用户令 2026-12-05：我要真后台——i内核派单不再前台开窗，任务在 server 端无头页里跑。

架构（方案讨论稿 v2.1 收敛共识）：
- 复用 monitor_daemon.py L190-240 takeover 模式：headless Chromium 加载工作台 index.html
  → 页内跑真实前端（同一 agent loop / 全工具 / collab 全家桶）→ 窗即能力同权。
- 每个被派单的组起一个专属无头页（上限 MAX_HEADLESS_TEAMS=3 并跑，防单页崩溃全组灭）；
  页内用 window.ZFCollab.openWindowsForTeam(members, team_id, task) 开协作窗
  （真窗+per-lane 标记+协议头首条触发模型轮+bind 回绑，产出链闭环，与前台同链）。
- 组态真源=cc._save_teams 落盘组档案（不另建 team_map，防双源漂移）；
  页崩重建后按 cc.team_snapshot(team_id).members 重开窗。
- 敏感词 confirm 等弹窗默认 dismiss（保守路线：任务可由同伴 inject 重派）。

对外接口（被 plugins/route.collab/main.py 在 host='ikernel' 时调用）：
  spawn_for_team(team_id, members, task)  -> {'ok': bool, 'opened': int, 'detail': str}
  status()                                -> {'ok': True, 'workers': {...}}
"""
import json
import os
import threading
import time

MAX_HEADLESS_TEAMS = 3   # 并跑无头组页上限（Q1 内存共识：每组建页但组数封顶）
_BOOT_WAIT_MS = 15000    # 【2026-12-05 bravo 修BugA】固定8s盲等废弃，改为 _ZFCOLLAB_READY_JS 就绪轮询（此值仅作兜底上限；实测 collab.js 慢于8s加载→开0窗）
# 页内真实就绪判据：ZFCollab 开窗能力在=前端协作组件已加载（与开窗前置同口径）
_ZFCOLLAB_READY_JS = "(function(){ return !!(window.ZFCollab && typeof window.ZFCollab.openWindowsForTeam === 'function'); })()"
_WATCHDOG_TICK = 5       # 看护循环 tick 秒

_lock = threading.RLock()
_workers = {}            # team_id -> worker dict
_log = lambda msg: print('[headless_workers] %s' % msg, flush=True)


def _data_file():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'headless_workers.json')


def _save_state():
    """落盘 worker 状态（进程重启后 status() 仍可查；页不重建，等下次派单触发）。"""
    try:
        snap = {}
        for tid, w in list(_workers.items()):
            snap[tid] = {
                'state': w['state'],
                'opened': w.get('opened', 0),
                'rebuilt': w.get('rebuilt', 0),
                'updated_at': w.get('updated_at', 0),
            }
        os.makedirs(os.path.dirname(_data_file()), exist_ok=True)
        with open(_data_file(), 'w', encoding='utf-8') as f:
            json.dump({'workers': snap, 'updated_at': time.time()}, f, ensure_ascii=False, indent=1)
        return True
    except Exception as e:
        _log('save_state failed: %s' % e)
        return False


def _open_js(members, team_id, task):
    """页内执行的开窗脚本：调 ZFCollab.openWindowsForTeam（与前台 app-ikernel 同链）。
    返回 JSON 字符串 {opened: n, chatIds: [...]}。"""
    members_json = json.dumps(members, ensure_ascii=False)
    task_js = json.dumps(task or '', ensure_ascii=False)
    return (
        "(function(){"
        "  if (!window.ZFCollab || typeof window.ZFCollab.openWindowsForTeam !== 'function')"
        "    return JSON.stringify({opened: 0, chatIds: [], err: 'ZFCollab not loaded'});"
        "  try {"
        "    var members = %s;"
        "    var opened = window.ZFCollab.openWindowsForTeam(members, %s, %s) || [];"
        "    return JSON.stringify({opened: opened.length, chatIds: opened.map(function(c){return c.id;})});"
        "  } catch (e) { return JSON.stringify({opened: 0, chatIds: [], err: String(e && e.message || e)}); }"
        "})()" % (members_json, json.dumps(team_id), task_js)
    )


def _worker_loop(w):
    """单组无头页主循环：起页 → 开窗 → 看护自愈（页死重建，组态从 cc.team_snapshot 取）。"""
    tid = w['team_id']
    pw = None
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        w['state'] = 'failed'
        w['detail'] = 'playwright 不可用: %s' % e
        _log('team %s playwright import failed: %s' % (tid, e))
        return

    def _get_members():
        """组态真源：cc.team_snapshot（落盘组档案），不另建映射（Q2 共识）。"""
        try:
            import collab_channel as cc
            snap = cc.team_snapshot(tid) or {}
            ms = snap.get('members') or {}
            out = []
            for code, info in ms.items():
                if str(code).startswith('_'):
                    continue
                out.append({'codename': str(code)})
            return out
        except Exception as e:
            _log('team %s snapshot failed: %s' % (tid, e))
            return []

    port = os.environ.get('ZF_PORT', '8630')
    url = 'http://127.0.0.1:%s/index.html' % port
    task = w.get('task', '')
    rebuilt = 0

    while w['state'] in ('starting', 'running', 'rebuilding'):
        try:
            pw = sync_playwright().start()
            browser = pw.chromium.launch(headless=True)
            ctx = browser.new_context(viewport={'width': 1280, 'height': 800})
            # 弹窗默认 dismiss（Q4 共识：保守路线，敏感词消息被拒=任务可由同伴 inject 重派）
            ctx.on('dialog', lambda d: d.dismiss())
            page = ctx.new_page()
            page.goto(url, wait_until='domcontentloaded', timeout=30000)
            # 【2026-12-05 bravo 修BugA】固定8s盲等→轮询等 ZFCollab 真就绪（实测8s时 collab.js 未加载完→opened 0→误判重建）
            try:
                page.wait_for_function(_ZFCOLLAB_READY_JS, timeout=_BOOT_WAIT_MS)
            except Exception:
                _log('team %s: ZFCollab not ready in %sms, try open anyway' % (tid, _BOOT_WAIT_MS))

            # 开窗（首启用派单 members；重建时从组档案取）
            members = w.get('members') or _get_members()
            if not members:
                members = [{'codename': c} for c in (w.get('fallback_codes') or [])]
            r = page.evaluate(_open_js(members, tid, task))
            try:
                rj = json.loads(r) if isinstance(r, str) else (r or {})
            except Exception:
                rj = {'opened': 0, 'err': 'bad eval return'}
            if rj.get('err'):
                w['detail'] = 'openWindowsForTeam: %s' % rj['err']
            w['opened'] = int(rj.get('opened') or 0)
            w['chat_ids'] = rj.get('chatIds') or []
            if w['opened'] > 0:
                w['state'] = 'running'
                if rebuilt:
                    w['rebuilt'] = rebuilt
                _log('team %s: %d windows opened (rebuilt=%s)' % (tid, w['opened'], rebuilt))
                _save_state()
            else:
                # 开 0 窗：ZFCollab 未加载/页异常 → 20s 后重试一轮（state 保持 rebuilding）
                w['state'] = 'rebuilding'
                _log('team %s: opened 0 windows, retry in 20s (%s)' % (tid, w.get('detail', '')))

            # 看护循环：页活着就守；页死/evaluate 失败 → 重建
            while w['state'] in ('running', 'rebuilding'):
                time.sleep(_WATCHDOG_TICK)
                try:
                    # 【2026-12-05 bravo 修BugB看护】旧判据 __zfBootOk/chat-list 全仓无 setter 恒 false→页死误判→无限重建（7b32 rebuilt 42）；换真实判据
                    alive = bool(page.evaluate(_ZFCOLLAB_READY_JS))
                except Exception:
                    alive = False
                if not alive:
                    raise RuntimeError('page dead')
                # 【2026-12-05 bravo 修BugC】页活但开0窗：每4 tick(≈20s)重试开窗（旧代码只守不试，卡死 rebuilding 永不开窗）
                if w['state'] == 'rebuilding':
                    _retry_ticks = int(w.get('_retry_ticks', 0) or 0) + 1
                    w['_retry_ticks'] = _retry_ticks
                    if _retry_ticks >= 4:
                        w['_retry_ticks'] = 0
                        _mem2 = w.get('members') or _get_members()
                        if not _mem2:
                            _mem2 = [{'codename': c} for c in (w.get('fallback_codes') or [])]
                        _r2 = page.evaluate(_open_js(_mem2, tid, task))
                        try:
                            _rj2 = json.loads(_r2) if isinstance(_r2, str) else (_r2 or {})
                        except Exception:
                            _rj2 = {'opened': 0}
                        if int(_rj2.get('opened') or 0) > 0:
                            w['state'] = 'running'
                            w['opened'] = int(_rj2.get('opened') or 0)
                            w['chat_ids'] = _rj2.get('chatIds') or []
                            w['updated_at'] = time.time()
                            _log('team %s: retry open %d windows ok' % (tid, w['opened']))
                            _save_state()

        except Exception as e:
            rebuilt += 1
            w['state'] = 'rebuilding'
            w['rebuilt'] = rebuilt
            w['last_error'] = str(e)[:200]
            _log('team %s: page rebuild #%d (%s)' % (tid, rebuilt, str(e)[:100]))
            _save_state()
            time.sleep(5)
        finally:
            try:
                if pw:
                    pw.stop()
            except Exception:
                pass

    w['updated_at'] = time.time()
    _save_state()
    _log('team %s worker loop exit, state=%s' % (tid, w['state']))


def spawn_for_team(team_id, members=None, task='', fallback_codes=None):
    """为组起无头协作师页。幂等：已在跑直接返回现状。"""
    with _lock:
        w = _workers.get(team_id)
        if w and w['state'] in ('starting', 'running', 'rebuilding'):
            return {'ok': True, 'opened': w.get('opened', 0), 'detail': 'already running (%s)' % w['state']}
        running = sum(1 for x in _workers.values() if x['state'] in ('starting', 'running', 'rebuilding'))
        if running >= MAX_HEADLESS_TEAMS:
            return {'ok': False, 'opened': 0,
                    'detail': 'headless team limit reached (%d), 老组收口(done)后自动释放名额' % MAX_HEADLESS_TEAMS}
        w = {
            'team_id': team_id,
            'members': members or [],
            'fallback_codes': fallback_codes or [],
            'task': task or '',
            'state': 'starting',
            'opened': 0,
            'rebuilt': 0,
            'chat_ids': [],
            'updated_at': time.time(),
            'detail': '',
        }
        _workers[team_id] = w
        t = threading.Thread(target=_worker_loop, args=(w,), name='hw-%s' % team_id[-8:], daemon=True)
        w['thread'] = t
        t.start()
        _save_state()
        return {'ok': True, 'opened': 0, 'detail': 'headless worker starting'}


def stop_team(team_id):
    """组收口(done)后释放无头页。"""
    with _lock:
        w = _workers.get(team_id)
        if not w:
            return {'ok': True, 'detail': 'no worker'}
        w['state'] = 'stopped'
        _workers.pop(team_id, None)
        _save_state()
        return {'ok': True, 'detail': 'stopped'}


def status():
    with _lock:
        out = {}
        for tid, w in _workers.items():
            out[tid] = {k: w.get(k) for k in ('state', 'opened', 'rebuilt', 'chat_ids', 'detail', 'last_error', 'updated_at') if k in w}
        return {'ok': True, 'workers': out, 'limit': MAX_HEADLESS_TEAMS}
