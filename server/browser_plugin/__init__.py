# -*- coding: utf-8 -*-
"""browser_plugin —— 独立可插拔浏览器内核包。

外部使用方式（引擎/任何项目均可）：

    import sys; sys.path.insert(0, r'<路径>/server')
    from browser_plugin import engine

    # 执行内置动作
    engine.dispatch_or('goto', {'url': 'https://zf3d.com'})

    # 注册自定义动作（扩展点）
    @engine.register('my_zf3d_login')
    def my_login(eng, params):
        s = engine.get_session(params.get('session') or 'default')
        def _do(s):
            ctx, page = s._ensure()
            page = s._pick_page(None)
            page.goto('https://www.zf3d.com/login.asp')
            ...
            return {'ok': True}
        return s.run(_do)

会话隔离：每个 session 一个 profile 目录，登录态互不干扰。
动作注册表：engine.list_actions() 查看全部，unregister() 可移除。
"""
from . import engine
from . import engine_x  # [20261205 浏览器自动化攻坚 bravo] 前沿扩展动作包（dialogs/api_call/emulate/smart_wait/smart_click/smart_fill/har_export），经 engine.register() 注册表挂载，零侵入
from . import engine_x2  # [20261205 二期攻坚 bravo] 二期动作包（snapshot双档/har_record/observe/act/extract/human_click/human_type/smart覆盖兜底/actions_doc/download_check），零侵入覆盖挂载
from . import engine_x3  # [20261206 三期攻坚 bravo] 三期动作包（frames/stealth/route_mock/storage/cdp/pdf/aria_snapshot/snapshot v3/observe-act-extract-smart-human v3 frame穿透+shadow deep自愈），零侵入挂载
from . import engine_x4
from . import actions_capture  # [20261206 第9组-B2 bravo] 域拆包挂载（@register 注册不变）
from . import actions_content  # [20261206 第9组-B2 bravo] 域拆包挂载（@register 注册不变）
from . import actions_data  # [20261206 第9组-B2 bravo] 域拆包挂载（@register 注册不变）
from . import actions_dom  # [20261206 第9组-B2 bravo] 域拆包挂载（@register 注册不变）
from . import actions_misc  # [20261206 第9组-B2 bravo] 域拆包挂载（@register 注册不变）
from . import actions_nav  # [20261206 第9组-B2 bravo] 域拆包挂载（@register 注册不变）
from . import actions_sessions  # [20261206 第9组-B2 bravo] 域拆包挂载（@register 注册不变）  # [20261206 四期攻坚 bravo] 四期动作包（shadow_deep/net_capture/tab_group/vclick），零侵入挂载
from .engine import (register, unregister, list_actions, get_session,
                     close_session, list_sessions, BrowserSession)
