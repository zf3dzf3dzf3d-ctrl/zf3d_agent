/* ============================================================
 * zf-fps-guard.js - FPS 全局守卫/自动降级真源（FPS攻坚战·二批 2026-12-05 alpha）
 * ============================================================
 * 背景：全站已有 12+ 处 window.FpsGuard.allow('xxx') 消费点
 *   （app-avatar-doll/app-extras/app-kite/app-minimap/app-starmap/
 *    rocket-launch/inline-page-health…），但定义文件一直不存在，
 *    "FPS 自动降级"体系有名无实——所有守卫都是死代码。
 * 本文件补上真源：全局 rAF 帧率统计 + 低帧自动降级 + 手动强制降级。
 *
 * API（与既有消费点完全对齐，零改动接入）：
 *   FpsGuard.fps()          -> 当前帧率（整数，2s 滑动窗口）
 *   FpsGuard.allow(name)    -> 降级期间返回 false（消费方跳过装饰/动画）
 *   FpsGuard.isDegraded()   -> 是否处于降级态
 *   FpsGuard.forceDegrade(bool) -> 手动强制降级/解除（zfQuickBoost 已在用）
 *
 * 策略：
 *   - 帧率 < 10 且持续 2s  -> 自动进入降级（保护性止损，防"越卡越画、越画越卡"）
 *   - 帧率 > 25 且持续 3s  -> 自动退出降级（恢复动画）
 *   - 页面隐藏(document.hidden)暂停统计，回前台 1s 内恢复基线，防误判
 *   - rAF 循环自身每帧只做计数（零渲染开销）；降级期间统计照跑，以便自动恢复
 * ============================================================ */
(function () {
    'use strict';
    if (window.FpsGuard) return; // 幂等：重复加载不重挂

    var _frames = 0;            // 窗口内帧计数
    var _winStart = 0;          // 统计窗口起点
    var _fps = 60;              // 对外帧率
    var _lowSince = 0;          // 低帧起始时刻（0=不在低帧态）
    var _highSince = 0;         // 恢复帧起始时刻
    var _degraded = false;      // 自动降级态
    var _forced = false;        // 手动强制降级（zfQuickBoost）
    var LOW_FPS = 10, LOW_MS = 2000, HIGH_FPS = 25, HIGH_MS = 3000;

    function _loop(ts) {
        if (!_winStart) { _winStart = ts; _frames = 0; }
        _frames++;
        var span = ts - _winStart;
        if (span >= 2000) {
            _fps = Math.round(_frames * 1000 / span);
            _frames = 0; _winStart = ts;
            if (!document.hidden) {
                var now = ts;
                if (_fps < LOW_FPS) {
                    if (!_lowSince) _lowSince = now;
                    _highSince = 0;
                    if (!_degraded && now - _lowSince >= LOW_MS) _degraded = true;
                } else if (_fps > HIGH_FPS) {
                    if (_degraded) {
                        if (!_highSince) _highSince = now;
                        if (now - _highSince >= HIGH_MS) { _degraded = false; _lowSince = 0; _highSince = 0; }
                    } else { _lowSince = 0; }
                } else { /* 中间带：维持现状，两个计时都不动 */ }
            }
        }
        requestAnimationFrame(_loop);
    }

    // 页面隐藏回前台：重置统计窗口，防止隐藏期累计的稀疏帧被误判为低帧
    document.addEventListener('visibilitychange', function () {
        if (!document.hidden) { _winStart = 0; _frames = 0; _lowSince = 0; _highSince = 0; }
    });

    window.FpsGuard = {
        fps: function () { return _fps; },
        allow: function (name) {
            // 手动强制降级或自动降级期间，拒绝一切装饰性渲染
            return !(_forced || _degraded);
        },
        isDegraded: function () { return _forced || _degraded; },
        forceDegrade: function (on) { _forced = !!on; if (!on) { _lowSince = 0; _highSince = 0; } }
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function () { requestAnimationFrame(_loop); });
    } else {
        requestAnimationFrame(_loop);
    }
})();
