// ========== browser_control.js - 工具定义 ==========
// 朱峰智能体无限 5.1.2 - 内置浏览器工具（Playwright 持久化会话）
// 后端执行逻辑: tools/minimal/backend/browser_control.py

window.Tools = window.Tools || { allTools: {} };
if (!window.Tools.allTools['browser_control']) {
    window.Tools.allTools['browser_control'] = {
    
        type: 'function',
        function: {
            name: 'browser_control',
            description: '内置浏览器工具（Playwright 持久化会话）：打开网页、截图、点击、填表、读取页面正文、执行 JS。登录态持久化。用户要求「打开某网站/看看这个网页/帮我登录/在网页上发帖/查一下这个页面的内容」时调用。',
            parameters: {
                type: 'object',
                properties: {
                    action: {
                        type: 'string',
                        description: '操作类型（enum 95 动作，本字段描述仅为速查节选；全量释义见 public/js/tools-defs-browser.js 同名字段，或调 actions_doc 动作实时获取引擎注册表自描述清单）：open=新标签打开；goto=当前页跳转；snapshot=可交互元素ref快照；click=点击；fill=填文本；net_capture=网络抓包；shadow_deep=闭影穿透；vclick=视觉定位兜底；其余动作名见 enum',
                        enum: ["act", "actions_doc", "api_call", "archive_site", "aria_snapshot", "auto_relogin", "back", "bookmarks_add", "bookmarks_del", "bookmarks_import_chrome", "bookmarks_list", "cdp", "click", "close", "closetab", "console", "content", "credentials_delete", "credentials_list", "credentials_query", "credentials_restore", "credentials_save", "dialogs", "download_check", "download_list", "drag", "emulate", "evaluate", "extract", "fill", "forward", "frames", "goto", "har_export", "har_record", "human_click", "human_status", "human_type", "key", "kill_session", "map_site", "net_capture", "net_dump", "net_wait", "newtab", "newtabs", "observe", "ocr", "pdf", "press", "profile_mode_delete", "profile_mode_list", "profile_mode_restore", "profile_mode_save", "record_video", "reload", "resilience_status", "resize", "route_mock", "screenshot", "scrollinfo", "scrollto", "settings_get", "settings_set", "shadow_deep", "shot_element", "shot_jpeg", "smart_click", "smart_fill", "smart_wait", "snapshot", "solve_captcha", "status", "stealth", "storage", "stream_poll", "stream_start", "stream_stop", "switchtab", "tab_group", "tabs", "touch_human", "upload_file", "vclick", "viewsource", "wheel", "eval", "file", "open", "scroll", "site_memory", "site_note", "track_note", "track_save", "type"]
                    },
                    url: { type: 'string', description: '（open/goto）网址，可省略 https:// 自动补全' },                    selector: { type: 'string', description: "（click/type/fill）CSS 选择器，如 #kw、input[name='q']" },
                    text: { type: 'string', description: '（type/fill）要输入的文本；（click）要点击的可见文字（与 selector 二选一）；（track_note）跟踪备注内容；（track_save）本次快照备注' },
                    key: { type: 'string', description: '（press）按键名，如 Enter、Escape、Tab' },
                    script: { type: 'string', description: '（eval）要执行的 JS 表达式' },
                    session: { type: 'string', description: '会话名（默认 default）；（track_save/track_note）跟踪对象名（对应 public/项目记录/浏览器跟踪-<名>.md）' },
                    headless: { type: 'boolean', description: '是否无头模式（默认 true）。想亲眼看浏览器窗口时传 false' },
                    all: { type: 'boolean', description: '（close）是否关闭所有会话' },
                    path: { type: 'string', description: '（file）截图文件绝对路径' }
                },
                required: ['action']
            }
        }
    };
}
