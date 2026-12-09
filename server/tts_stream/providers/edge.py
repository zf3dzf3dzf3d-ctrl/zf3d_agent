# -*- coding: utf-8 -*-
"""
edge-tts 免费 provider（微软 Edge 在线朗读，无需 API Key）。
M2 TTS 去单点：作为 volc（火山方舟付费）的免费兜底第二跳。

契约与 volc.py 严格同构：synthesize_stream 是生成器，逐段 yield (audio_bytes, err_str)；
err 非空表示致命错误，worker 收到即 break。停止响应：逐帧检查 queue.stop_requested()，
收到停止即静默收尾（yield 最后一帧后 return），不广播 error。

流式设计：edge_tts.Communicate.stream() 逐块产出 mp3（azure 24kHz 24kbps mono），
每收到一个 audio chunk 立即 yield，首帧延迟 <1s，不等整段合成完。
"""
import asyncio
import threading
import time

from . import BaseProvider, register

DEFAULT_VOICE = 'zh-CN-XiaoxiaoNeural'

# 进程内事件循环桥：worker 线程（同步）→ asyncio（edge-tts 是 async 库）。
# 复用单一后台循环线程，避免每次合成新起 event loop 的开销与 Windows proactor 兼容问题。
_loop = None
_loop_lock = threading.Lock()


def _get_loop():
    """惰性创建常驻事件循环（daemon 线程）。线程安全。"""
    global _loop
    if _loop is None or _loop.is_closed():
        with _loop_lock:
            if _loop is None or _loop.is_closed():
                _loop = asyncio.new_event_loop()
                t = threading.Thread(
                    target=_loop.run_forever, daemon=True, name='edge-tts-loop')
                t.start()
    return _loop


class EdgeStreamProvider(BaseProvider):
    name = 'edge'

    def available(self):
        """edge-tts 模块可导入即可用（免费无 Key）。惰性 import：模块禁用不影响进程。"""
        try:
            import edge_tts  # noqa: F401
            return hasattr(edge_tts, 'Communicate')
        except Exception:
            return False

    def synthesize_stream(self, text, voice=None, rate=100, chunk_limit=0):
        """增量合成生成器：逐块 yield (mp3_bytes, '')；出错 yield (b'', err) 后停止。

        rate 语义对齐 volc：100 = 原速；edge-tts 用 +X%/−X% 后缀，换算 rate−100。
        stop 语义对齐 volc：queue.stop_requested() 置位后不再产出，静默结束。
        """
        from . import stop_requested as _stop_requested  # 延迟导入避免循环依赖
        try:
            import edge_tts
            if not hasattr(edge_tts, 'Communicate'):
                # 旧版本模块残留在 sys.modules（升级后未重启），强制重载自愈
                # （与 api_dispatch_post_extra._tts_synthesize 同款防御）
                import importlib
                edge_tts = importlib.reload(edge_tts)
                if not hasattr(edge_tts, 'Communicate'):
                    yield b'', 'edge_tts 模块异常（无 Communicate）'
                    return
        except Exception as e:
            yield b'', 'edge_tts 导入失败: %s' % e
            return

        # 音色路由：voice 支持两形态——volc 音色名（zh_female_xxx，与 edge 命名体系
        # 不同，直接换默认 Neural 音色）或 edge 原生音色（含 '-Neural' 后缀）
        v = (voice or '').strip() or DEFAULT_VOICE
        if '-Neural' not in v:
            v = DEFAULT_VOICE
        rate_suffix = '+%d%%' % max(-100, min(100, int(rate) - 100))

        async def _run(gen_state):
            com = edge_tts.Communicate(text, v, rate=rate_suffix)
            try:
                async for chunk in com.stream():
                    if _stop_requested() or gen_state['stop']:
                        return
                    ctype = chunk.get('type')
                    if ctype == 'audio':
                        data = chunk.get('data') or b''
                        if data:
                            gen_state['chunks'].append(bytes(data))
                    elif ctype == 'WordBoundary':
                        pass  # 字幕时间戳，本通道不用
            except Exception as e:
                gen_state['err'] = str(e)

        state = {'chunks': [], 'err': None, 'stop': False}
        fut = asyncio.run_coroutine_threadsafe(_run(state), _get_loop())

        # 流式转发：每 256ms 把已到手的音频块打包 yield，首帧快、停得也快。
        # （edge-tts 的 async stream 无法直接变同步生成器，此处用"攒批转发"折中：
        #  延迟上界 256ms ≈ 一帧 mp3 时长，前端无感。）
        sent = 0
        deadline = time.time() + 120  # 整段合成硬上限 120s，防微软服务悬挂
        while True:
            if fut.done():
                exc = fut.exception()
                if exc is not None:
                    state['err'] = str(exc)
                break
            if time.time() > deadline:
                state['err'] = 'edge-tts 合成超时(120s)'
                break
            if _stop_requested():
                state['stop'] = True
                # 不取消 fut：让协程自己看到 stop 标志后干净退出
                break
            if len(state['chunks']) > sent:
                batch = b''.join(state['chunks'][sent:])
                sent = len(state['chunks'])
                if batch:
                    yield batch, ''
            time.sleep(0.256)
        if state['stop']:
            return
        # 尾批：协程结束后把剩余块全部交出（哪怕 err 也不浪费已合成音频）
        if len(state['chunks']) > sent:
            batch = b''.join(state['chunks'][sent:])
            if batch:
                yield batch, ''
        if state['err']:
            yield b'', state['err']


register(EdgeStreamProvider())
