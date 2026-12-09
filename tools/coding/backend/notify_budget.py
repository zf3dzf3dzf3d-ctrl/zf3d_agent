# -*- coding: utf-8 -*-
"""notify_budget - 定时任务打扰预算（D5，按 key 令牌桶）。

对标：Prefect 全局并发/限流思路 + 移动端通知预算（notification budget）模式，
见 alpha 全球对标调研（项目记录《定时调度自动化攻坚战-成果与路线》第七节 D5 项）。

解决的问题：定时任务对"人/通道"的打扰要有上限——
  例如每 5 分钟轮询的任务失败时会 push 通知，20 个任务同时失败 = 一分钟 20 条轰炸。
  预算机制：同一 key（如 'push'、'user:zhang'）在滑动窗口内最多放行 N 条，
  超出 → 拒绝并记原因，接线层据此跳过通知/动作。

设计原则：
- 纯内存 + 可选落盘钩子：桶状态由调用方持有（本模块只做判定与消耗），
  进程重启桶清零属可接受语义（预算是软保护，非可靠性机制）。
- 线程安全版在接线层加锁；本模块提供函数级原语，schedule.py 持锁调用。
"""

DEFAULT_WINDOW_SECS = 3600   # 默认滑动窗口 1 小时
DEFAULT_MAX_TOKENS = 20      # 默认每窗口每 key 最多放行 20 次


class BudgetBook:
    """按 key 的滑动窗口令牌账本。非线程安全，调用方须持锁使用。"""

    def __init__(self, window_secs=None, max_tokens=None, max_keys=200):
        self.window_secs = int(window_secs or DEFAULT_WINDOW_SECS)
        self.max_tokens = int(max_tokens or DEFAULT_MAX_TOKENS)
        self.max_keys = int(max_keys)          # 防内存膨胀上限
        self.hits = {}                          # key -> [timestamp_ms, ...]

    def _prune(self, key, now_ms):
        arr = self.hits.get(key)
        if not arr:
            return
        cutoff = now_ms - self.window_secs * 1000
        while arr and arr[0] <= cutoff:
            arr.pop(0)

    def allow(self, key, now_ms=None):
        """判定并消耗一个令牌。返回 (bool, reason)。
        reason: ok / no-key / budget-exhausted:N-in-window / key-cap-full"""
        if not key:
            return False, 'no-key'
        now_ms = int(now_ms if now_ms is not None else _now_ms())
        self._prune(key, now_ms)
        arr = self.hits.get(key) or []
        if len(arr) >= self.max_tokens:
            return False, 'budget-exhausted:%d-in-window' % len(arr)
        if key not in self.hits and len(self.hits) >= self.max_keys:
            return False, 'key-cap-full'
        self.hits.setdefault(key, []).append(now_ms)
        return True, 'ok'

    def peek(self, key, now_ms=None):
        """只查不消耗：窗口内已用次数。"""
        now_ms = int(now_ms if now_ms is not None else _now_ms())
        self._prune(key, now_ms)
        return len(self.hits.get(key) or [])

    def reset(self, key=None):
        if key is None:
            self.hits.clear()
        else:
            self.hits.pop(key, None)


def _now_ms():
    import time
    return int(time.time() * 1000)


# A 轨接线约定（schedule.py notify 动作 / 失败通知路径使用）：
#   环境变量 ZF_NOTIFY_BUDGET_MAX 覆盖默认上限（0=禁用预算即不限）；
#   key 规范：'push'（全局推送）/ 'email' / 'user:<id>'，任务可传 budget_key 覆盖。
