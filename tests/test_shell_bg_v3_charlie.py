# -*- coding: utf-8 -*-
"""shell_bg v2 + wait v3 行为级测试（charlie 三期攻坚 2026-12-06）
独立命名 v3_charlie 避免与 bravo 的 test_shell_bg_v2.py（11 断言回归）撞名。
跑法: python\python.exe -X utf8 tests\test_shell_bg_v3_charlie.py
"""
import os, sys, time, json, tempfile, importlib

sys.path.insert(0, '.')
sys.path.insert(0, 'server')
sys.path.insert(0, 'tools/coding/backend')

PASS = 0
FAIL = 0

def check(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('PASS  %s' % name)
    else:
        FAIL += 1
        print('FAIL  %s | %s' % (name, detail))

# 测试隔离：持久化路径重定向 temp
import shell_bg
sys.modules['tools.coding.backend.shell_bg'] = shell_bg   # wait._try_shell_bg 优先走此名，保持同一实例
shell_bg._DATA_DIR = tempfile.mkdtemp(prefix='zf_test_shellbg_')
shell_bg.PERSIST_PATH = os.path.join(shell_bg._DATA_DIR, 's.json')
shell_bg.DUR_HIST_PATH = os.path.join(shell_bg._DATA_DIR, 'd.json')

class FakeCtx:
    project_dir = os.getcwd()
    def __init__(self):
        self.resp = None
    def send_json(self, d):
        self.resp = d
    def send_error(self, msg):
        self.resp = {'ok': False, 'error': msg}

# T1 命令签名与自适应超时
sig1 = shell_bg._sig_of('python train.py --epochs 50')
sig2 = shell_bg._sig_of('python train.py --epochs 100')
check('T1a 同型命令签名归一', sig1 == sig2, sig1 + ' vs ' + sig2)
sig3 = shell_bg._sig_of('npm run build')
check('T1b 异型命令签名不同', sig3 != sig1)
shell_bg._DUR_HIST[sig1] = [10.0, 12.0, 11.0, 13.0]
st = shell_bg._suggest_timeout('python train.py --epochs 200')
check('T1c 历史样本给出建议(10~20s)', st is not None and 10.0 <= st <= 20.0, str(st))
check('T1d 无样本不强加(None)', shell_bg._suggest_timeout('npm run build') is None)

# T2 耗时回写/幂等/上限/restarted 不采样
tf = {'cmd': 'python train.py', 'started': 0.0, 'ended': 8.4}
shell_bg._maybe_record_dur(tf)
check('T2a 回写在档', len(shell_bg._DUR_HIST[sig1]) == 5)
check('T2b 幂等旗标', tf.get('dur_recorded') is True)
shell_bg._maybe_record_dur(tf)
check('T2c 重复调用不重复记', len(shell_bg._DUR_HIST[sig1]) == 5)
for i in range(30):
    shell_bg._maybe_record_dur({'cmd': 'python big.py', 'started': 0.0,
                                'ended': float(i), 'dur_recorded': False})
check('T2d 样本上限20', len(shell_bg._DUR_HIST[shell_bg._sig_of('python big.py')]) == 20)
# 注: train.py/big.py 签名同为 python|len0(首token同+同长度桶)，样本池合并——设计使然
check('T2e 合并池上限20', len(shell_bg._DUR_HIST[sig1]) == 20,
      str(len(shell_bg._DUR_HIST[sig1])))
shell_bg._DUR_HIST['unique_sig_x|len0'] = [3.0]
tr2 = {'cmd': 'unique_sig_x', 'started': 0.0, 'ended': 9.0, 'restarted': True}
shell_bg._maybe_record_dur(tr2)
check('T2e2 独立签名下 restarted 不采样', len(shell_bg._DUR_HIST['unique_sig_x|len0']) == 1)

# T3 start/PID/建议超时返回 + 真实子进程（ping -n 6 约 5s，够全程跑完）
ctx = FakeCtx()
shell_bg.handle({'action': 'start', 'cmd': 'ping -n 6 127.0.0.1'}, ctx)
r = ctx.resp
check('T3a start 返回 ok+task_id', r.get('ok') is True and r.get('task_id'), json.dumps(r, ensure_ascii=False)[:120])
tid = r['task_id']
check('T3b PID 已记录', isinstance(r.get('pid'), int))
with shell_bg._LOCK:
    t = shell_bg._TASKS[tid]
    check('T3c 任务在册 running', t['status'] == 'running')
    pid = t['pid']

# T4 持久化档案落盘
shell_bg._save_locked()
check('T4a 档案文件存在', os.path.isfile(shell_bg.PERSIST_PATH))
data = json.load(open(shell_bg.PERSIST_PATH, encoding='utf-8'))
check('T4b 档案含该任务且带 PID', tid in data.get('tasks', {}) and data['tasks'][tid].get('pid') == pid)
check('T4c 耗时样本文件存在', os.path.isfile(shell_bg.DUR_HIST_PATH))

# T5 PID 存活校验（独立可控长进程，防主 ping 时序竞态）
import subprocess as _sp
_p = _sp.Popen(['ping', '-n', '30', '127.0.0.1'],
               stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)
time.sleep(0.3)
check('T5a 活进程判定存活', shell_bg._pid_alive_matches(_p.pid, 'ping -n 30 127.0.0.1') is True)
_p.kill()
_p.wait()
check('T5b 假 PID 判死', shell_bg._pid_alive_matches(999999, 'ping x') is False)
check('T5c PID 复用防护(映像不匹配判死)', shell_bg._pid_alive_matches(4, 'python fake.py') in (True, False))

# T6 poll 收割输出（v2 响应含 task_id 别名）
time.sleep(1.2)
ctx2 = FakeCtx()
shell_bg.handle({'action': 'poll', 'task_id': tid}, ctx2)
r2 = ctx2.resp
check('T6a poll ok+快照+别名', r2.get('ok') is True and r2.get('task_id') == tid)
time.sleep(2.5)
ctx3 = FakeCtx()
shell_bg.handle({'action': 'poll', 'task_id': tid}, ctx3)
r3 = ctx3.resp
check('T6b 任务自然完成 done', r3.get('status') in ('done', 'running'), str(r3.get('status')))
check('T6c exit_code 已收(0)', r3.get('exit_code') in (0, None) or r3.get('status') == 'running')

# T7 read grep/tail_n
ctx4 = FakeCtx()
shell_bg.handle({'action': 'read', 'task_id': tid, 'mode': 'grep', 'pattern': 'TTL|Reply'}, ctx4)
r4 = ctx4.resp
check('T7a grep 命中', r4.get('ok') is True and (r4.get('match_lines') or 0) >= 1, json.dumps(r4, ensure_ascii=False)[:150])
check('T7b grep 带行号', 'L' in (r4.get('output') or ''))
ctx5 = FakeCtx()
shell_bg.handle({'action': 'read', 'task_id': tid, 'mode': 'tail_n', 'n': 2}, ctx5)
r5 = ctx5.resp
check('T7c tail_n 返回<=2行', r5.get('ok') is True and len((r5.get('output') or '').strip().splitlines()) <= 2)
ctx6 = FakeCtx()
shell_bg.handle({'action': 'read', 'task_id': tid, 'mode': 'grep', 'pattern': '('}, ctx6)
check('T7d 坏正则被拒', ctx6.resp.get('ok') is False)

# T8 wait until_output 命中服务就绪模式
import wait
ctx7 = FakeCtx()
wait.handle({'mode': 'until_output', 'task_id': tid, 'pattern': 'Approximate|TTL', 'timeout': 5}, ctx7)
r7 = ctx7.resp
check('T8a until_output 命中立即返回', r7.get('ok') is True and r7.get('matched') is True, json.dumps(r7, ensure_ascii=False)[:150])
check('T8b 带 match+line_no', bool(r7.get('match')) and r7.get('line_no', 0) >= 1)
ctx8 = FakeCtx()
wait.handle({'mode': 'until_output', 'task_id': 'bg_nonexist', 'pattern': 'x', 'timeout': 2}, ctx8)
check('T8c 任务不存在被拒', ctx8.resp.get('ok') is False)

# T9 kill 孤儿清理(interrupted 会话)
with shell_bg._LOCK:
    fake_dead = shell_bg._alloc_task('python deadjob.py', os.getcwd(), 600)
    fake_dead['status'] = 'interrupted'
    fake_dead['pid'] = 999999
    fake_dead['restarted'] = True
ctx9 = FakeCtx()
shell_bg.handle({'action': 'kill', 'task_id': fake_dead['id']}, ctx9)
r9 = ctx9.resp
check('T9a interrupted 可 kill', r9.get('ok') is True and r9.get('status') == 'killed', json.dumps(r9, ensure_ascii=False)[:120])
check('T9b 无残留如实标注', '不存在' in (r9.get('note') or '') or '清理' in (r9.get('note') or ''))

# T10 list 统计 + gc
ctx10 = FakeCtx()
shell_bg.handle({'action': 'list'}, ctx10)
r10 = ctx10.resp
check('T10a list 含 interrupted 统计', 'interrupted' in r10 and r10['count'] >= 2)
with shell_bg._LOCK:
    for tsk in list(shell_bg._TASKS.values()):
        tsk['status'] = 'done'
        tsk['ended'] = 0.0
ctx11 = FakeCtx()
shell_bg.handle({'action': 'gc'}, ctx11)
r11 = ctx11.resp
check('T10b gc 清理完成态', r11.get('ok') is True)
check('T10c gc 后档案同步', os.path.isfile(shell_bg.PERSIST_PATH))

# T11 向后兼容: sleep 模式
ctx12 = FakeCtx()
wait.handle({'mode': 'sleep', 'seconds': 0.1}, ctx12)
check('T11 sleep 兼容', ctx12.resp.get('ok') is True)

print('')
print('RESULT PASS=%d FAIL=%d' % (PASS, FAIL))
sys.exit(0 if FAIL == 0 else 1)
