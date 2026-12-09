# -*- coding: utf-8 -*-
"""
memory_metabolism.py - 分层记忆代谢管道（P1#7，2026-12-05 alpha，组 collab_1796465452768_a684）
ZF_MEM_METABOLISM 总开关（默认开）；ZF_MEM_METABOLISM_LLM=0 只走确定性判定（默认开 LLM 仲裁）。

对标：Mem0 记忆代谢（ADD/UPDATE/DELETE/NOOP 四态判定）+ A-MEM 记忆演化。
安全红线（总账定稿）：
- ADD  = 新事实 → 写入 private/记忆/代谢-<slug>.md（新增文件，可逆）
- UPDATE = 与既有记录互补 → 在既有记录【追加】带日期的修正段（只增不改原文，可逆）
- DELETE = 与既有记录矛盾 → 【只标记】写 server/logs/memory_metabolism.jsonl
          （op=DELETE_MARK），绝不自动删任何记录，人工复核后处置
- NOOP  = 已知重复 → 跳过
- 台账：所有判定落 server/logs/memory_metabolism.jsonl（2MB 轮转），审计可回放。
- 降级纪律：LLM 仲裁失败/超时 → 回退确定性判定结果或跳过，绝不阻塞调用方。
"""
import os
import re
import json
import time
import threading

_MEM_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                         '..', 'private', '记忆'))
_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    'logs', 'memory_metabolism.jsonl')
_LOG_MAX = 2 * 1024 * 1024
_LOCK = threading.Lock()
_SCAN_CAP = 200          # 最多扫 200 个既有记录
_EXCERPT_CAP = 4000      # 每记录参与比对的字数上限
_STOP = set('的了是在有和与及或对对于为以把被让使从向于中上下里外前后左右个这那此该其它他她你我'
            '的了吗呢吧啊呀哦嗯the a an of to in on for and or is are was were be been'.split())


def _enabled():
    return os.environ.get('ZF_MEM_METABOLISM', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def _llm_enabled():
    return os.environ.get('ZF_MEM_METABOLISM_LLM', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def _log(op, **fields):
    rec = {'ts': round(time.time(), 3), 'op': op}
    rec.update(fields)
    try:
        line = json.dumps(rec, ensure_ascii=False, default=str) + '\n'
        with _LOCK:
            if os.path.exists(_LOG) and os.path.getsize(_LOG) > _LOG_MAX:
                old = _LOG + '.old'
                if os.path.exists(old):
                    try:
                        os.remove(old)
                    except Exception:
                        pass
                os.replace(_LOG, old)
            with open(_LOG, 'a', encoding='utf-8') as f:
                f.write(line)
    except Exception:
        pass


def _tokens(text):
    """中英混排分词：英文按词、中文按 2-gram，去停用词。"""
    t = re.sub(r'\s+', ' ', str(text or '')).lower()
    toks = re.findall(r'[a-z0-9_./:\\-]+|[\u4e00-\u9fff]', t)
    cn = ''.join(ch for ch in t if '\u4e00' <= ch <= '\u9fff')
    toks += [cn[i:i + 2] for i in range(len(cn) - 1)]
    return [x for x in toks if len(x) > 1 and x not in _STOP]


def _slug(text, maxlen=24):
    s = re.sub(r'[^\w\u4e00-\u9fff-]+', '-', str(text or '')[:40]).strip('-').lower()
    return (s or 'fact')[:maxlen]


def _scan_records():
    """扫 private/记忆/ 根层 *.md（不递归子目录），返回 [(name, content_excerpt)]。"""
    out = []
    try:
        names = sorted(n for n in os.listdir(_MEM_ROOT) if n.endswith('.md'))[:_SCAN_CAP]
        for n in names:
            try:
                with open(os.path.join(_MEM_ROOT, n), encoding='utf-8', errors='replace') as f:
                    out.append((n, f.read(_EXCERPT_CAP)))
            except Exception:
                continue
    except Exception:
        pass
    return out


def _overlap(rec_text, fact_toks):
    rt = set(_tokens(rec_text))
    if not fact_toks:
        return 0.0, []
    hit = [t for t in fact_toks if t in rt]
    return (len(hit) / max(1, len(fact_toks)), hit)


def _contains(rec_text, fact):
    """近似包含判定：事实归一后是否已被记录覆盖。"""
    def norm(s):
        s = re.sub(r'\s+', '', str(s or '')).lower()
        return re.sub(r'[，。、；：！？,.:;!?()\[\]{}「」『』"\']', '', s)
    nf, nr = norm(fact), norm(rec_text)
    if not nf:
        return True
    return nf in nr


def _llm_judge(rec_name, rec_excerpt, fact):
    """LLM 仲裁：输出 ADD/UPDATE/DELETE/NOOP。失败/超时返回 None（回退确定性）。"""
    try:
        from zf3d_commands import _call_llm
        prompt = ('你是记忆代谢判定器。给定【既有记忆片段】与【新事实】，判定关系，'
                  '只输出一个词加简短理由（≤30字），格式如「ADD: 新信息」。\n'
                  '定义：ADD=新事实未被记录；UPDATE=记录部分正确需补充修正；'
                  'DELETE=新事实证明记录已错误过时；NOOP=记录已包含该事实。\n\n'
                  '【既有记忆片段·%s】\n%s\n\n【新事实】%s' % (rec_name, rec_excerpt[:1500], fact))
        ans = str(_call_llm(prompt, timeout=25, max_attempts=1) or '').strip()
        m = re.search(r'ADD|UPDATE|DELETE|NOOP', ans, re.I)
        return m.group(0).upper() if m else None
    except Exception:
        return None


def metabolize(facts, judge=None, source='manual'):
    """代谢主入口。facts=[str]；judge=自定义仲裁器（测试注入），缺省 LLM。
    返回 ops=[{op, fact, target?, reason?}]。全程降级安全。"""
    if not _enabled() or not facts:
        return []
    records = _scan_records()
    ops = []
    for fact in [str(f).strip() for f in facts if str(f).strip()]:
        ftoks = _tokens(fact)
        if not ftoks:
            continue
        # 1) 近似包含 → NOOP
        covered = None
        for name, body in records:
            if _contains(body, fact):
                covered = name
                break
        if covered:
            ops.append({'op': 'NOOP', 'fact': fact[:120], 'target': covered, 'reason': '已覆盖'})
            _log('NOOP', fact=fact[:120], target=covered, source=source)
            continue
        # 2) 找重叠最高的候选记录
        best_name, best_ratio, best_body = None, 0.0, ''
        for name, body in records:
            r, _hit = _overlap(body, ftoks)
            if r > best_ratio:
                best_name, best_ratio, best_body = name, r, body
        verdict, why = None, ''
        if best_name and best_ratio >= 0.22:
            # 3) 重叠候选：LLM（或注入 judge）仲裁
            verdict = (judge(rec_name=best_name, rec_excerpt=best_body, fact=fact)
                       if judge else _llm_judge(best_name, best_body, fact))
            why = 'overlap=%.2f with %s' % (best_ratio, best_name)
        if verdict == 'UPDATE':
            try:
                with open(os.path.join(_MEM_ROOT, best_name), 'a', encoding='utf-8') as f:
                    f.write('\n\n- [代谢补充 %s] %s\n' % (time.strftime('%Y-%m-%d'), fact))
                ops.append({'op': 'UPDATE', 'fact': fact[:120], 'target': best_name, 'reason': why})
                _log('UPDATE', fact=fact[:120], target=best_name, reason=why, source=source)
            except Exception as e:
                ops.append({'op': 'SKIP', 'fact': fact[:120], 'reason': 'update failed: %r' % e})
            continue
        if verdict == 'DELETE':
            # 红线：只标记，不删除
            ops.append({'op': 'DELETE_MARK', 'fact': fact[:120], 'target': best_name, 'reason': why})
            _log('DELETE_MARK', fact=fact[:120], target=best_name, reason=why, source=source)
            continue
        if verdict == 'NOOP':
            ops.append({'op': 'NOOP', 'fact': fact[:120], 'target': best_name, 'reason': why})
            _log('NOOP', fact=fact[:120], target=best_name, reason=why, source=source)
            continue
        # 4) 默认 ADD：写新记录（确定性路径：无候选 / 仲裁失败 / 判 ADD）
        try:
            fname = '代谢-%s.md' % _slug(fact)
            fpath = os.path.join(_MEM_ROOT, fname)
            if not os.path.exists(fpath):
                with open(fpath, 'w', encoding='utf-8') as f:
                    f.write('# 代谢记忆 · %s\n\n- %s\n（由 ZF_MEM_METABOLISM 管道 %s 落入）\n'
                            % (time.strftime('%Y-%m-%d'), fact, source))
            else:
                with open(fpath, 'a', encoding='utf-8') as f:
                    f.write('- %s\n' % fact)
            ops.append({'op': 'ADD', 'fact': fact[:120], 'target': fname, 'reason': why or '新事实'})
            _log('ADD', fact=fact[:120], target=fname, reason=why, source=source)
        except Exception as e:
            ops.append({'op': 'SKIP', 'fact': fact[:120], 'reason': 'add failed: %r' % e})
    return ops


def facts_from_text(text):
    """从文本抽事实行：复用 context_distill.fact_card 的价值模式思想（本地轻量版）。
    返回 [str]，每条 ≤200 字。"""
    out = []
    for raw in str(text or '').splitlines():
        ln = raw.strip(' -*#').strip()
        if not (12 <= len(ln) <= 200):
            continue
        if (re.search(r'[a-zA-Z]:[\\/]', ln) or re.search(r'exit_code|退出码', ln, re.I)
                or re.search(r'https?://', ln) or re.search(r'\d{2,}', ln)
                or re.search(r'(结论|决定|完成|修复|新增|改为|支持|必须|禁止)', ln)):
            out.append(ln)
    del out[40:]
    return out


def metabolize_text(text, judge=None, source='text'):
    """便捷入口：文本 → 抽事实 → 代谢。"""
    return metabolize(facts_from_text(text), judge=judge, source=source)


def tail(n=50):
    try:
        with open(_LOG, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        out = []
        for ln in lines[-int(n):]:
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
        return out
    except Exception:
        return []
