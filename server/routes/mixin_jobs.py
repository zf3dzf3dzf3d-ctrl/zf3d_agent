# -*- coding: utf-8 -*-
"""Mixin Jobs：后台流水线任务化异步壳（可编排后台流水线 P0）。

设计（零改 swarm_pipeline 内核）：
  - POST /api/jobs/submit   起 daemon 线程包 swarm_pipeline.run_pipeline，立即返 job_id
  - GET  /api/jobs          最近任务列表
  - GET  /api/jobs/<id>     单任务状态
  - GET  /api/jobs/<id>/transcript  按 session_id 拼 agent_turns 多角色对话流
  - POST /api/jobs/<id>/resume      手动审核续跑（复用内核 resume_verdict，P1 接线，此处先占位）

状态机：queued -> running -> done(exit0) / await_review(exit3) / failed(其余)
正文只存 agent_turns（内核 persist 写），jobs 表只存摘要，transcript 经 session_id 关联回看。
"""

def _dbg(where, e):
    """受控调试钩子【吞异常治理 2026-12-02 bravo】：默认 no-op（行为等价 pass）；
    设 ZF_DEBUG=1 时打印被吞掉的异常，供排查。不引入日志洪水。
    【吞异常治理 2026-12-06 charlie】logging 自带 handler 异常隔离（不向调用方抛），
    去 try 直调。【拷贝同步 2026-12-07 delta】全路由 72 份受控钩子对齐唯一真源 _shared.py。"""
    import os
    if os.environ.get("ZF_DEBUG"):
        log.info(f"[zf-dbg] {where}: {type(e).__name__}: {e}")

from routes._shared import *
from routes.mixin_base import MixinBase
import threading

from util_log import get_logger

log = get_logger('jobs')
# 并发上限：信号量限同时跑的流水线数，超出则 worker 阻塞排队（status 保持 queued）
_JOBS_SEM = threading.Semaphore(4)
_JOBS_SEQ = [0]
_JOBS_SEQ_LOCK = threading.Lock()


def _gen_job_id():
    with _JOBS_SEQ_LOCK:
        _JOBS_SEQ[0] += 1
        n = _JOBS_SEQ[0]
    return 'job-%d-%02d' % (int(time.time()), n)


def _brief_report(report, exit_code):
    """把内核 report dict 压成有界摘要存 report_json（不塞正文）。"""
    try:
        stages = report.get('stages') if isinstance(report, dict) else None
        names = list(stages.keys()) if isinstance(stages, dict) else []
        out = {
            'exit': exit_code,
            'id': report.get('id') if isinstance(report, dict) else None,
            'stages_done': names,
            'elapsed': round(time.time() - report['t0'], 1) if isinstance(report, dict) and report.get('t0') else None,
        }
        if isinstance(report, dict) and report.get('error'):
            out['error'] = str(report['error'])[:500]
        if exit_code == 3 and isinstance(report, dict) and report.get('verdict'):
            out['verdict_brief'] = str(report['verdict'])[:2000]
        return json.dumps(out, ensure_ascii=False)
    except Exception:
        return json.dumps({'exit': exit_code}, ensure_ascii=False)


def _pipeline_logger(tag):
    def _log(msg):
        try:
            log.info('[job:%s] %s' % (tag, msg))
        except Exception as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/mixin_jobs.py:L58", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
    return _log


def _run_pipeline_worker(job_id, cfg, cwd):
    """daemon 线程 worker：跑一条流水线并按返回码写终态。"""
    import db as _db
    _db.update_job(job_id, status='running', stage='planning', heartbeat=True)

    # [指挥舱 2026-11-02] 心跳线程：running 期间每 15s 刷 heartbeat_at/updated_at，
    # 让前端区分"慢"与"僵死"（心跳断>120s 黄灯）。锁审计：update_job 内部自取
    # db 连接与提交，不持任何外部锁，无重入死锁风险；daemon=True 不阻塞进程退出。
    _hb_stop = threading.Event()

    def _heartbeat():
        while not _hb_stop.wait(15):
            try:
                _db.update_job(job_id, heartbeat=True)
            except Exception as e:  # 吞异常治理 2026-12-02 bravo
                _dbg("server/routes/mixin_jobs.py:L77", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】

    _hb = threading.Thread(target=_heartbeat, daemon=True)
    _hb.start()

    # [增量落库] 运行中每完成一个阶段就把 report 摘要写回，面板实时可见；
    # [指挥舱] 同时写 stage=最后一个完成的阶段名（前端推导当前进行中的阶段）
    def _on_stage(rep):
        try:
            stages = rep.get('stages') if isinstance(rep, dict) else None
            cur = list(stages.keys())[-1] if isinstance(stages, dict) and stages else 'planning'
            _db.update_job(job_id, report_json=_brief_report(rep, None), stage=cur)
        except Exception as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/mixin_jobs.py:L90", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】

    try:
        with _JOBS_SEM:
            try:
                import swarm_pipeline
                import pipeline_checkpoint as _pc
                # [世界级编排·checkpoint 2026-12-06 bravo] worker 把 job_id 传入内核：
                # 每阶段完成即落持久检查点（workflow_runs/nodes/events 三表，对齐 alpha 设计稿 4.2），
                # 进程崩溃重启后 resume 可从最后完成阶段恢复，不从头重跑（省 token/时间）。
                exit_code, report = swarm_pipeline.run_pipeline(
                    cfg, cwd=cwd, log=_pipeline_logger(job_id), on_stage=_on_stage,
                    checkpoint_store=_pc.store, job_id=job_id)
            except Exception as e:
                import traceback
                _hb_stop.set()
                _db.update_job(job_id, status='failed',
                               error='worker异常: %s\n%s' % (e, traceback.format_exc()[:2000]))
                return
        # [指挥舱] finally 语义：无论正常/异常路径，停心跳前做最后一次 flush 保底
    finally:
        _hb_stop.set()
    # 映射终态
    if exit_code == 0:
        status = 'done'
    elif exit_code == 3:
        status = 'await_review'
    else:
        status = 'failed'
    sid = report.get('id') if isinstance(report, dict) else cfg.get('session')
    _db.update_job(job_id, status=status,
                   report_json=_brief_report(report, exit_code),
                   session_id=sid,
                   error=(report.get('error') if isinstance(report, dict) and status == 'failed' else None))


class MixinJobs(MixinBase):

    # ---------- POST /api/jobs/upload ----------（2026-10-22 新增：新建任务附件图片落盘）
    def _handle_jobs_upload(self):
        """接收 {filename, data_b64}（兼容 dataURL），存 public/uploads/jobs/，返回 url。
        供前端粘贴图片卡片上传；静态服务直接按 /uploads/jobs/<file> 访问。"""
        import re as _re
        import base64
        try:
            data = self._read_json() or {}
            _jchk = self._require_json()  # fix3#83: JSON解析失败直接400，杜绝空参走默认动作
            if _jchk:
                return
        except Exception:
            data = {}
        raw = str(data.get('data_b64') or '')
        name = str(data.get('filename') or 'attach.png')
        if raw[:60].find(',') >= 0 and raw[:30].startswith('data:'):
            raw = raw.split(',', 1)[1]
        try:
            blob = base64.b64decode(raw)
        except Exception:
            self._send_json({'ok': False, 'error': 'base64 解码失败'}, code=400)
            return
        if len(blob) > 8 * 1024 * 1024:
            self._send_json({'ok': False, 'error': '附件超过8MB'}, code=413)
            return
        # [R-1 健壮性] 扩展名白名单：防上传 .svg/.html 等可被静态服务直接访问并执行的类型（存储型 XSS）
        _ext = ('.' + name.rsplit('.', 1)[-1].lower()) if '.' in name else ''
        if _ext not in ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp'):
            self._send_json({'ok': False, 'error': '仅支持图片格式(png/jpg/gif/webp/bmp)'}, code=400)
            return
        safe = _re.sub(r'[^A-Za-z0-9._-]', '_', name)[:60] or 'attach.png'
        fn = '%d_%s' % (int(time.time() * 1000), safe)
        d = os.path.join(PUBLIC_DIR, 'uploads', 'jobs')
        try:
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, fn), 'wb') as f:
                f.write(blob)
        except Exception as e:
            self._send_json({'ok': False, 'error': '保存失败: %s' % e}, code=500)
            return
        self._send_json({'ok': True, 'url': '/uploads/jobs/' + fn, 'name': name})

    # ---------- POST /api/jobs/submit ----------
    def _handle_jobs_submit(self):
        import db as _db
        try:
            data = self._read_json() or {}
            _jchk = self._require_json()  # fix3#83: JSON解析失败直接400，杜绝空参走默认动作
            if _jchk:
                return
        except Exception:
            data = {}
        if not isinstance(data, dict):
            data = {}
        goal = str(data.get('goal') or '').strip()
        # 【2026-10-22 调整】允许无 goal 提交：只要粘贴了附件卡片（文本/图片）即可，
        # 正文拼进 goal（后端 swarm_pipeline 只消费 goal，附件走 extra_ctx 需 goal 非空）
        if not goal:
            goal = str(data.get('context') or '').strip()[:200] or '(未填写目标，见任务附件)'
        cfg = dict(data)            # 透传 planners/builders/reviewers/summarize/decision_gate 等
        cfg['goal'] = goal
        job_id = _gen_job_id()
        session_id = str(cfg.get('session') or ('pl-' + str(int(time.time()))))
        cfg['session'] = session_id   # 固定 session，便于 submit 后立即知道关联键
        cwd = os.path.abspath(data.get('cwd') or BASE_DIR)
        if not _db.create_job(job_id, goal, session_id, json.dumps(cfg, ensure_ascii=False)):
            self._send_json({'ok': False, 'error': '建任务失败'}, code=500)
            return
        t = threading.Thread(target=_run_pipeline_worker,
                             args=(job_id, cfg, cwd), daemon=True)
        t.start()
        self._send_json({'ok': True, 'job_id': job_id, 'session_id': session_id, 'status': 'queued'})

    # ---------- POST /api/jobs/<id>/resume ----------
    def _handle_jobs_resume(self, job_id):
        """[P1 审核续跑回路] 手动审核续跑：读原任务 cfg，注入用户裁决为内核
        resume_verdict，跳过策划/收口/决策门，直接施工→审核→总结。
        复用同一 job_id/session_id，transcript 续写（前台可回看完整多角色流）。
        内核 resume_verdict 原为死变量（主体从未消费），本次接线才真正生效。"""
        import db as _db
        job = _db.get_job(job_id)
        if not job:
            self._send_json({'ok': False, 'error': '任务不存在: %s' % job_id}, code=404)
            return
        # [世界级编排·checkpoint 2026-12-06 bravo] resume 放宽：
        # ① await_review（决策断点，原语义保留）② failed/interrupted + 有checkpoint（崩溃恢复续跑）
        _pc_ok = False
        try:
            import pipeline_checkpoint as _pc
            _pc_ok = _pc.has_checkpoint(job_id)
        except Exception:
            _pc_ok = False
        if job.get('status') != 'await_review' and not _pc_ok:
            self._send_json({'ok': False,
                             'error': '仅 await_review 或（中断遗留+checkpoint）可续跑，当前=%s'
                                      % job.get('status')},
                            code=409)
            return
        try:
            data = self._read_json() or {}
            _jchk = self._require_json()  # fix3#83: JSON解析失败直接400，杜绝空参走默认动作
            if _jchk:
                return
        except Exception:
            data = {}
        verdict = str(data.get('verdict') or '').strip()
        if not verdict and not _pc_ok:
            self._send_json({'ok': False, 'error': '缺少 verdict（用户裁决文本）'}, code=400)
            return
        try:
            cfg = json.loads(job.get('cfg_json') or '{}')
        except Exception:
            cfg = {}
        cfg['goal'] = job.get('goal') or cfg.get('goal') or ''
        cfg['session'] = job.get('session_id') or ('pl-' + str(int(time.time())))
        cfg['resume_verdict'] = verdict
        cfg['decision_gate'] = False  # 续跑不再触发决策断点，防二次 return3 死循环
        # [世界级编排·checkpoint 2026-12-06 bravo] 有 checkpoint 时激活崩溃恢复：
        # 内核按最后完成阶段自动跳过重跑（复用裁决/施工/审核产物）；用户显式裁决优先级最高。
        if _pc_ok:
            cfg['resume_from_checkpoint'] = True
        cwd = os.path.abspath(data.get('cwd') or BASE_DIR)
        _db.update_job(job_id, status='queued')
        t = threading.Thread(target=_run_pipeline_worker,
                             args=(job_id, cfg, cwd), daemon=True)
        t.start()
        self._send_json({'ok': True, 'job_id': job_id, 'session_id': cfg['session'],
                         'status': 'queued', 'resumed': True,
                         'from_checkpoint': _pc_ok})

    # ---------- GET /api/jobs[/<id>[/transcript]] ----------
    def _handle_jobs_get(self, path):
        import db as _db
        rest = path[len('/api/jobs'):].strip('/')
        if not rest:
            rows = _db.list_jobs(limit=100)
            self._send_json({'ok': True, 'jobs': rows})
            return
        parts = rest.split('/')
        job_id = parts[0]
        job = _db.get_job(job_id)
        if not job:
            self._send_json({'ok': False, 'error': '任务不存在: %s' % job_id}, code=404)
            return
        if len(parts) >= 2 and parts[1] == 'transcript':
            sid = job.get('session_id') or ''
            turns = _db.get_agent_turns(sid)
            flow = [{'role': t.get('role'), 'content': t.get('content'),
                     'turn_no': t.get('turn_no'), 'created_at': t.get('created_at')}
                    for t in turns]
            self._send_json({'ok': True, 'job_id': job_id, 'session_id': sid,
                             'status': job.get('status'), 'count': len(flow), 'turns': flow})
            return
        # 默认返回单任务状态：解析 cfg_json 为 cfg 字段透出（供前端「失败重跑」复用原配置），
        # 同时移除原始 cfg_json 大字符串，向后兼容（不消费 cfg 的旧前端无影响）。
        raw_cfg = job.pop('cfg_json', None)
        try:
            job['cfg'] = json.loads(raw_cfg or '{}')
        except Exception:
            job['cfg'] = {}
        # [世界级编排·checkpoint 2026-12-06 bravo] 透出可恢复检查点摘要（前端可显示「从断点恢复」）
        try:
            import pipeline_checkpoint as _pc
            _cp = _pc.checkpoint_summary(job_id)
            if _cp:
                job['checkpoint'] = _cp
        except Exception:
            pass
        self._send_json({'ok': True, 'job': job})
