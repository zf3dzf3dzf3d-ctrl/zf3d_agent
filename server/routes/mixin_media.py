# -*- coding: utf-8 -*-
"""媒体录制路由 Mixin：录音（系统音频/麦克风）+ 录屏（ffmpeg gdigrab → MP4）。

路由（与 3.x 老版本接口保持一致）：
  POST /api/record-devices           列出录音设备
  POST /api/record-start             开始录音 {保存目录, 设备索引}
  POST /api/record-stop              停止录音 {音量倍数}
  POST /api/record-status            录音状态
  POST /api/record-logs              录音诊断日志
  POST /api/screenrecord-devices     列出 dshow 音频设备
  POST /api/screenrecord-select-area 弹出区域选择遮罩
  POST /api/screenrecord-start       开始录屏
  POST /api/screenrecord-stop        停止录屏（同步等转码）
  POST /api/screenrecord-status      录屏状态
  POST /api/screenrecord-logs        录屏日志
"""

def _dbg(where, e):
    """受控调试钩子【吞异常治理 2026-12-02 bravo】：默认 no-op（行为等价 pass）；
    设 ZF_DEBUG=1 时打印被吞掉的异常，供排查。不引入日志洪水。
    【吞异常治理 2026-12-06 charlie】logging 自带 handler 异常隔离（不向调用方抛），
    去 try 直调。【拷贝同步 2026-12-07 delta】全路由 72 份受控钩子对齐唯一真源 _shared.py。"""
    import os
    if os.environ.get("ZF_DEBUG"):
        log.info(f"[zf-dbg] {where}: {type(e).__name__}: {e}")

import os
import sys
import time
import threading

from util_log import get_logger

log = get_logger('media')
SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

from routes.mixin_base import MixinBase


class MixinMedia(MixinBase):

    # 供录音/录屏默认保存到当前浏览目录（由文件树前端传入；后端兜底桌面）
    _最后打开的文件夹 = ""
    _录屏设置 = {}

    def _media_save_dir(self, body_save_dir):
        保存目录 = str(body_save_dir or '').strip()
        if not 保存目录:
            保存目录 = MixinMedia._最后打开的文件夹 or os.path.join(os.path.expanduser('~'), 'Desktop')
        return 保存目录

    # ==================== 录音 ====================
    def _handle_record_devices(self):
        try:
            from audio_recorder import 录音器
            self._send_json(录音器.列出设备())
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    def _handle_record_start(self):
        # 【设备安全域 P5 2026-12-06 bravo】录音=audio 域四级闸门：域开关(ZF_DEV_AUDIO)
        # →util_policy 策略判定(device.audio)→桌面真人确认(会话授权TTL内免重复)
        # →audit_chain 哈希链审计。fail-closed：任何环节异常=拒绝。
        # （原 fix3#154 确认门语义并入 guard() 第3级，补齐域级开关/规则化审批/审计三维）
        try:
            _sp = os.path.normpath(os.path.join(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))), 'server'))
            if _sp not in sys.path:
                sys.path.insert(0, _sp)
            import util_device_domains as _devdom
            _ok, _why, _dec = _devdom.guard('audio', 'record-start', actor='web')
        except (ImportError, AttributeError, OSError):
            _ok, _why = False, '设备安全域闸门异常，fail-closed 拒绝'
        if not _ok:
            self._send_json({'ok': False, 'err': _why}, 403)
            return
        try:
            body = self._read_json()
            _jchk = self._require_json()  # fix3#83: JSON解析失败直接400，杜绝空参走默认动作
            if _jchk:
                return
        except Exception:
            body = {}
        保存目录 = self._media_save_dir(body.get('保存目录'))
        设备索引 = body.get('设备索引')
        try:
            from audio_recorder import 录音器, _写诊断日志
            结果 = 录音器.开始录制(保存目录, 设备索引)
            _写诊断日志('开始录音', {'成功': bool(结果.get('成功')), '设备': 结果.get('设备', ''),
                              '引擎': 结果.get('引擎', ''), '错误': 结果.get('错误', '')})
            self._send_json(结果)
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    def _handle_record_stop(self):
        try:
            body = self._read_json()
            _jchk = self._require_json()  # fix3#83: JSON解析失败直接400，杜绝空参走默认动作
            if _jchk:
                return
        except Exception:
            body = {}
        try:
            from audio_recorder import 录音器, _写诊断日志
            音量倍数 = body.get('音量倍数', 1.0)
            结果 = 录音器.停止录制(音量倍数)
            _写诊断日志('停止录音', {'成功': bool(结果.get('成功')), '音量倍数': 音量倍数,
                              '静音': bool(结果.get('静音')), '保存路径': 结果.get('保存路径', ''),
                              '时长秒': 结果.get('时长秒', 0), '错误': 结果.get('错误', '')})
            self._send_json(结果)
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    def _handle_record_status(self):
        try:
            from audio_recorder import 录音器
            self._send_json(录音器.查询状态())
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    def _handle_record_logs(self):
        try:
            body = self._read_json()
            _jchk = self._require_json()  # fix3#83: JSON解析失败直接400，杜绝空参走默认动作
            if _jchk:
                return
        except Exception:
            body = {}
        try:
            from audio_recorder import 查询诊断日志
            self._send_json({'成功': True, '日志列表': 查询诊断日志(body.get('限制', 100))})
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    # ==================== 录屏 ====================
    def _handle_screenrecord_settings(self):
        """前端启动录屏前读取默认设置（音频模式/帧率/音量等）"""
        try:
            设置 = dict(MixinMedia._录屏设置 or {})
            # 缺省值与前端 _srStart 的兜底保持一致
            设置.setdefault('音频模式', 'mic')
            设置.setdefault('帧率', 30)
            设置.setdefault('麦克风音量', 1.0)
            设置.setdefault('麦克风静音', False)
            设置.setdefault('系统音量', 1.0)
            设置.setdefault('系统静音', False)
            设置.setdefault('dshow设备名', '')
            self._send_json({'成功': True, '设置': 设置})
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    def _handle_screenrecord_devices(self):
        try:
            from 录屏器 import 录屏器
            self._send_json(录屏器.列出dshow设备())
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    def _handle_screenrecord_select_area(self):
        """弹出全屏遮罩框选录制区域（tkinter，阻塞直到选完/取消）"""
        try:
            import tkinter as tk
            from 区域选择 import 区域选择
            root = tk.Tk()
            root.withdraw()
            选择器 = 区域选择(root)
            结果 = 选择器.弹出()
            root.destroy()
            if 结果:
                self._send_json({'成功': True, '区域': 结果})
            else:
                self._send_json({'成功': False, '错误': '用户取消了区域选择'})
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    def _handle_screenrecord_start(self):
        # 【设备安全域 P5 2026-12-06 bravo】录屏=screen 域四级闸门：域开关(ZF_DEV_SCREEN)
        # →util_policy 策略判定(device.screen)→桌面真人确认(会话授权TTL内免重复)
        # →audit_chain 哈希链审计。fail-closed：任何环节异常=拒绝。
        # （收口 v52#154 半边覆盖残余：录音/录屏统一走安全域中枢，域级开关+审计补齐）
        try:
            _sp = os.path.normpath(os.path.join(os.path.dirname(os.path.dirname(
                os.path.dirname(os.path.abspath(__file__)))), 'server'))
            if _sp not in sys.path:
                sys.path.insert(0, _sp)
            import util_device_domains as _devdom
            _ok, _why, _dec = _devdom.guard('screen', 'record-start', actor='web')
        except (ImportError, AttributeError, OSError):
            _ok, _why = False, '设备安全域闸门异常，fail-closed 拒绝'
        if not _ok:
            self._send_json({'ok': False, 'err': _why}, 403)
            return
        try:
            body = self._read_json()
            _jchk = self._require_json()  # fix3#83: JSON解析失败直接400，杜绝空参走默认动作
            if _jchk:
                return
        except Exception:
            body = {}
        保存目录 = self._media_save_dir(body.get('保存目录'))
        x = body.get('x', 0); y = body.get('y', 0)
        w = body.get('w', 0); h = body.get('h', 0)
        帧率 = body.get('帧率', 30)
        音频模式 = body.get('音频模式', 'mic')
        dshow设备名 = body.get('dshow设备名', '')
        麦克风音量 = body.get('麦克风音量', 1.0)
        麦克风静音 = body.get('麦克风静音', False)
        系统音量 = body.get('系统音量', 1.0)
        系统静音 = body.get('系统静音', False)
        点击效果 = body.get('点击效果', False)
        点击音效 = body.get('点击音效', False)
        音效音量 = body.get('音效音量', 50)

        # 前端用百分比(0~200)；兼容 0~1 倍率
        def _规范音量(值, 默认值):
            try:
                数值 = float(值)
                if 数值 > 2:
                    数值 /= 100.0
                return max(0.0, min(2.0, 数值))
            except (TypeError, ValueError):
                return 默认值
        麦克风音量 = _规范音量(麦克风音量, 1.0)
        系统音量 = _规范音量(系统音量, 1.0)

        MixinMedia._录屏设置.update({
            '帧率': 帧率, '音频模式': 音频模式, 'dshow设备名': dshow设备名,
            '麦克风音量': 麦克风音量, '麦克风静音': 麦克风静音,
            '系统音量': 系统音量, '系统静音': 系统静音,
            '点击效果': 点击效果, '点击音效': 点击音效, '音效音量': 音效音量,
        })
        try:
            from 录屏器 import 录屏器
            结果 = 录屏器.开始录制(保存目录, x, y, w, h, 帧率, 音频模式, dshow设备名,
                               麦克风音量, 麦克风静音, 系统音量, 系统静音,
                               点击效果, 点击音效, 音效音量)
            self._send_json(结果)
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    # ==================== 对话拖拽出浏览器 → 无缝弹出独立窗口 ====================
    @staticmethod
    def _find_pythonw():
        """优先项目自带 python/pythonw.exe，其次当前解释器。"""
        cand = os.path.join(SERVER_DIR, '..', 'python', 'pythonw.exe')
        if os.path.exists(cand):
            return cand
        return sys.executable

    def _handle_chatbox_pop(self):
        """接收前端拖拽生成 .pyw 代码，用 pythonw 直接运行（不落盘到固定位置，
        写入 %TEMP%，窗口自身会 GetCursorPos 弹在鼠标松手位置 → 无缝衔接）。
        【S-12 修复 2026-12-03 charlie】原实现把请求体代码直接 Popen 执行=匿名 RCE；
        补两道闸：①仅本机回环 IP；②桌面真人确认（fail-closed，30s 内连拖免连环弹窗）。"""
        try:
            import subprocess, tempfile
            # 闸1：仅本机回环（非回环一律拒，XFF 伪造一并拒）
            ip = self.client_address[0] if getattr(self, "client_address", None) else ""
            xfwd = str(self.headers.get("X-Forwarded-For", "") or "").strip()
            if ip not in ("127.0.0.1", "::1") or (xfwd and xfwd not in ("127.0.0.1", "::1")):
                self._send_json({'成功': False, '错误': '独立窗口弹出仅限本机使用'})
                return
            try:
                body = self._read_json()
                _jchk = self._require_json()  # fix3#83: JSON解析失败直接400，杜绝空参走默认动作
                if _jchk:
                    return
            except Exception:
                body = {}
            py = str(body.get('py') or '')
            if not py or 'tkinter' not in py:
                self._send_json({'成功': False, '错误': 'py 内容无效'})
                return
            # 闸2：桌面真人确认（fail-closed：超时/拒绝/异常=不执行）
            try:
                from util_desktop_confirm import require_desktop_confirm
                if not require_desktop_confirm(
                        "检测到对话窗口拖拽弹出请求（将在本机运行一个小程序）。\n\n"
                        "允许弹出请点【是】；非本人操作请点【否】。",
                        endpoint="chatbox-pop", ttl=30.0, box_timeout=30.0):
                    self._send_json({'成功': False, '错误': '桌面确认未通过，已拒绝弹出'})
                    return
            except Exception as e:
                self._send_json({'成功': False, '错误': f'桌面确认链路异常，已拒绝弹出: {e}'})
                return
            d = tempfile.mkdtemp(prefix='zfchat_')
            path = os.path.join(d, '独立窗口.pyw')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(py)
            flags = 0
            if hasattr(subprocess, 'DETACHED_PROCESS'):
                flags |= subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW
            subprocess.Popen([self._find_pythonw(), path],
                             cwd=d, close_fds=True,
                             creationflags=flags if os.name == 'nt' else 0)
            self._send_json({'成功': True, '路径': path})
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    def _handle_screenrecord_stop(self):
        try:
            from 录屏器 import 录屏器, _写日志
            _写日志('API:screenrecord-stop', '信息', '前端调用停止录屏API')
            结果 = 录屏器.停止并等待完成(超时秒=300)
            _写日志('API:screenrecord-stop响应', '信息',
                    f"成功={结果.get('成功')} 保存路径={结果.get('保存路径', '')}")
            self._send_json(结果)
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    def _handle_screenrecord_status(self):
        try:
            from 录屏器 import 录屏器
            self._send_json(录屏器.查询状态())
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    def _handle_screenrecord_logs(self):
        try:
            body = self._read_json()
            _jchk = self._require_json()  # fix3#83: JSON解析失败直接400，杜绝空参走默认动作
            if _jchk:
                return
        except Exception:
            body = {}
        try:
            from 录屏器 import 录屏器
            会话ID = body.get('会话ID', '')
            self._send_json(录屏器.查询录屏日志(会话ID if 会话ID else None))
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    def _handle_screenrecord_log(self):
        """前端发来的日志（桌面版同名接口移植）"""
        try:
            body = self._read_json()
            _jchk = self._require_json()  # fix3#83: JSON解析失败直接400，杜绝空参走默认动作
            if _jchk:
                return
        except Exception:
            body = {}
        try:
            from 录屏器 import _写日志
            消息 = body.get('消息', '')
            _写日志('前端日志', '信息', 消息)
            self._send_json({'成功': True})
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})

    def _handle_screenrecord_test_volume(self):
        """试听音量：用系统声音文件按当前音量倍数直接播放（桌面版移植）"""
        try:
            body = self._read_json()
            _jchk = self._require_json()  # fix3#83: JSON解析失败直接400，杜绝空参走默认动作
            if _jchk:
                return
        except Exception:
            body = {}
        try:
            import tempfile
            import shutil as _shutil
            import subprocess as _sub
            音量倍数 = body.get('音量倍数', 1.0)
            # 跨平台：优先 PATH 中的 ffmpeg，其次 ffmpeg_path 单源，最后常见安装位置
            # 【盘符治理 2026-12-05 alpha】C:\ffmpeg 字面量 → ffmpeg_path.resolve() 单源
            try:
                from ffmpeg_path import resolve as _ffp_resolve  # fix2#210 单源
                _ff_single = _ffp_resolve()
            except (ImportError, OSError):  # 吞异常治理 2026-12-06 charlie：单源模块缺失/解析环境错误；None 后续候选链仍兜底
                _ff_single = None
            _ffmpeg_candidates = [
                _shutil.which('ffmpeg'),
                _ff_single,
                '/usr/local/bin/ffmpeg',      # macOS (Homebrew Intel) / Linux
                '/opt/homebrew/bin/ffmpeg',   # macOS (Homebrew Apple Silicon)
                '/usr/bin/ffmpeg',
            ]
            _ffmpeg_path = next((p for p in _ffmpeg_candidates if p and os.path.exists(p)), None)
            if not _ffmpeg_path:
                # ffmpeg 缺失必须回响应（裸 return dict 会被调用方丢弃，前端无任何反馈）
                self._send_json({'成功': False, '错误': '未找到 ffmpeg，请安装后加入 PATH（macOS: brew install ffmpeg / Linux: apt install ffmpeg）'})
                return
            # 跨平台测试音源：优先系统自带提示音，找不到则用 ffmpeg 生成正弦波
            # 【盘符治理 2026-12-05 alpha】Windows 音源 → %SystemRoot%\Media
            if sys.platform == 'win32':
                _wmedia = os.path.join(os.environ.get('SystemRoot', 'C:' + os.sep + 'Windows'), 'Media')
                源音频 = os.path.join(_wmedia, 'chord.wav')
                if not os.path.exists(源音频):
                    源音频 = os.path.join(_wmedia, 'ding.wav')
            elif sys.platform == 'darwin':
                源音频 = '/System/Library/Sounds/Glass.aiff'
            else:
                源音频 = '/usr/share/sounds/alsa/Front_Center.wav'
            生成正弦波 = not os.path.exists(源音频)
            临时wav = os.path.join(tempfile.gettempdir(), f'_sr_test_{int(time.time()*1000)}.wav')
            vol = max(0, 音量倍数)
            if 生成正弦波:
                # 无系统提示音时用 ffmpeg 直接生成 1 秒 440Hz 正弦波
                cmd = [_ffmpeg_path, '-y', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1',
                       '-af', f'volume={vol}', '-ar', '44100', '-ac', '2', 临时wav]
            else:
                cmd = [_ffmpeg_path, '-y', '-i', 源音频,
                       '-af', f'volume={vol}',
                       '-ar', '44100', '-ac', '2', 临时wav]
            _sub.run(cmd, capture_output=True, timeout=10,
                     creationflags=_sub.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            if os.path.exists(临时wav) and os.path.getsize(临时wav) > 100:
                def _播放():
                    try:
                        if sys.platform == 'win32':
                            import winsound
                            winsound.PlaySound(临时wav, winsound.SND_FILENAME)
                        elif sys.platform == 'darwin':
                            _sub.Popen(['afplay', 临时wav])
                        else:
                            # Linux：优先 paplay，其次 aplay（不支持 mp3，但此处为 wav）
                            _player = _shutil.which('paplay') or _shutil.which('aplay')
                            if _player:
                                _sub.Popen([_player, 临时wav])
                        os.remove(临时wav)
                    except Exception as e:  # 吞异常治理 2026-12-02 bravo
                        _dbg("server/routes/mixin_media.py:L326", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
                threading.Thread(target=_播放, daemon=True).start()
                self._send_json({'成功': True})
            else:
                self._send_json({'成功': False, '错误': '音频生成失败'})
        except Exception as e:
            self._send_json({'成功': False, '错误': str(e)})
