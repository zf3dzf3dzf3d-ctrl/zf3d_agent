// ========== tools-defs-browser.js ==========
// 内置浏览器工具：browser_control（Playwright 持久化会话，可打开网页/截图/点击/填表/读正文，登录态跨重启保留）
window.registerToolDefs({
  tools: {
    "browser_control": {
      "type": "function",
      "function": {
        "name": "browser_control",
        "description": "内置浏览器工具（Playwright，登录态持久化于 server/data/browser_profile/，跨重启保留）：打开网页、截图、点击、滚动、填表、读正文、执行 JS。用户要求「打开网站/看网页/帮我登录/网页发帖/查页面内容」时调用。【存档习惯】调查一个网站后应立即 map_site 抓全站链接 + archive_site 存入网站档案（public/项目记录/网站档案/），防止浏览后遗忘，方便后期复查。【站点记忆】open/goto 时会自动附带该站历史记忆（private/记忆/站点/，用户不可见）；调查中总结出该站的经验/教训（如选择器技巧、登录流程、注意事项）请用 action=site_note 沉淀（严禁写密码），下次打开自动回读，越用越聪明。【会话回收自愈】若返回体含 session_recycled:true，表示该会话空闲超时被自动回收过（浏览器上下文已重开、登录态保留）——此时页面状态可能已重置，如与预期不符请重新 open/goto，不要误判为网页故障。【三期前沿动作】frames=全frame清单；stealth=指纹伪装开关；route_mock=网络拦截mock；storage=cookies/localStorage读写清（登录态可迁移）；cdp=CDP裸命令直通（危险命令黑名单拦截）；pdf=页面导出；aria_snapshot=无障碍树；snapshot 支持 deep=1 穿shadow+同源iframe 深查、frame=参数跨 iframe；observe/act/extract/smart_click/smart_fill/human_click/human_type 全部支持 frame 穿透+deep shadow 自愈。【四期攻坚动作】shadow_deep=closed shadow DOM 穿透（CDP DOM.getDocument depth=-1 pierce=True 连 closed 一起抓，开源 locator 做不到的世界级独门能力；mode=tree 行式树含 backendNodeId + text= 按文本搜节点；mode=html/node 回查 outerHTML+视口坐标，node 可 click=true 人性行为轨迹直击闭影内元素）；net_capture=network 响应体全量落盘（mode=on/off/status/list/clear，body 落 private/browser_net/<会话>/，keyword 过滤+max_body_mb 封顶防爆盘，先 on 再导航）；tab_group=标签组批量管理（mode=list 按域名聚合分组/close/reload/close_others，url=子串匹配选组，跨域多标签批量操作）；vclick=视觉定位兜底第7级自愈（截图→模板匹配→质心坐标→人性行为轨迹点击；mode=save+rect=[x,y,w,h] 从当前截图裁剪存模板库 private/browser_vtpl/，或 image=指定模板图路径；之后 template=模板名+threshold 相似度匹配，click=false 只定位不点；cv2 优先无则自动降级 PIL 金字塔 NCC）。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": ["act", "actions_doc", "api_call", "archive_site", "aria_snapshot", "auto_relogin", "back", "bookmarks_add", "bookmarks_del", "bookmarks_import_chrome", "bookmarks_list", "cdp", "click", "close", "closetab", "console", "content", "credentials_delete", "credentials_list", "credentials_query", "credentials_restore", "credentials_save", "dialogs", "download_check", "download_list", "drag", "emulate", "evaluate", "extract", "fill", "forward", "frames", "goto", "har_export", "har_record", "human_click", "human_status", "human_type", "key", "kill_session", "map_site", "net_capture", "net_dump", "net_wait", "newtab", "newtabs", "observe", "ocr", "pdf", "press", "profile_mode_delete", "profile_mode_list", "profile_mode_restore", "profile_mode_save", "record_video", "reload", "resilience_status", "resize", "route_mock", "screenshot", "scrollinfo", "scrollto", "settings_get", "settings_set", "shadow_deep", "shot_element", "shot_jpeg", "smart_click", "smart_fill", "smart_wait", "snapshot", "solve_captcha", "status", "stealth", "storage", "stream_poll", "stream_start", "stream_stop", "switchtab", "tab_group", "tabs", "touch_human", "upload_file", "vclick", "viewsource", "wheel", "eval", "file", "open", "scroll", "site_memory", "site_note", "track_note", "track_save", "type"],
              "description": "open=当前标签跳转/首次新开；newtab=新开一个标签页并直接打开 url（一个浏览器多网址并存，默认上限30个）；newtabs=批量开标签（urls=网址数组，最多30个，每个 url 过安全闸门，单个失败不影响其余，返回各标签 index）；switchtab=切换活动标签（index=标签序号，或 ref 风格 index 从 tabs 结果取）；closetab=关闭指定标签（index 或 all）；goto=当前页跳转（结果自动附带 ref 快照）；back=后退；content=读取页面正文文本；snapshot=生成可交互元素 ref 快照；screenshot=截图；click=点击（ref/selector/text/x+y 四选一，推荐用快照里的 ref）；scroll=滚动页面（y=像素数 正数向下/负数向上，to=top/bottom，selector=滚动到该元素）；type=在输入框逐字输入；fill=清空后填入文本（ref 或 selector）；press=按键如 Enter；eval=执行 JS 表达式；tabs=列出所有标签页（含 index/url/title，供 switchtab/closetab 用）；close=关闭会话(all=true 关全部)；file=按 path 读取截图返回 base64；map_site=抓取当前页面同域全部链接；archive_site=抓链接落档网站档案；site_note=沉淀本站经验/教训到站点记忆（配 text，严禁写密码）；site_memory=读取站点记忆（配 domain 可选，默认当前站）；dialogs=对话框自动处理（mode=accept/dismiss/manual + prompt_text 自动填入）；api_call=带页面登录态发 HTTP 请求（自动携 cookies/UA，method/headers/body 可选）；emulate=设备/地理/语言/时区仿真（device='iPhone 14' 等、geolocation={latitude,longitude}）；smart_wait=智能等待（mode=network/selector/ms，支持 url 参数一步到位导航+等待，等条件不盲睡）；smart_click=自愈点击（text='登录' 语义定位，ref 失效自动沿文本→aria→id/class 链自愈）；smart_fill=自愈填写（text 定位输入框 + value 填入）；har_export=HAR 1.2 标准网络档案导出（可导入 DevTools 回放分析）；har_record=context级保真HAR录制(start/stop)；observe=结构化观察可交互元素候选(返回真选择器不进模型)；act=语义动作派发click/fill/press/select自动定位+settle等待；extract=CSS选择器批量提取元素字段；human_click=人性行为鼠标点击(贝塞尔轨迹+微抖动)；human_type=人性行为键盘输入(逐字节奏+clear控制)；actions_doc=引擎注册表动作自描述清单；download_check=下载落盘验证与最近下载查询；shadow_deep=closed shadow DOM 穿透树（mode=tree 列树含 backendNodeId + text 搜索 / mode=html+backend_node_id 回查 outerHTML / mode=node+click=true 直击闭影元素）；net_capture=网络响应体全量落盘（mode=on/off/status/list/clear）；tab_group=标签组批量管理（mode=list/close/reload/close_others + url 子串选组）；vclick=视觉定位兜底（mode=save+rect 存模板或 image=模板图路径；template+threshold 匹配点击，click=false 只定位不点）；auto_relogin=当前页疑似登录页时，从密码库取该站账号自动填表登录；bookmarks_add=添加书签（url 必填）；bookmarks_del=删除书签（按 url）；bookmarks_import_chrome=从本机 Chrome/Edge/Brave 收藏导入全部书签；bookmarks_list=列出全部书签；console=读取页面控制台/错误日志（F12 Console）；level=error 只看错误，clear=true 读后清空；credentials_delete=删除凭据表中指定 key 的登录态；credentials_list=列出凭据表全部登录态条目；credentials_query=查询某域名全部历史登录态（含其他工作台，供打开网站前提示/借用）；credentials_restore=把凭据表中该域登录态恢复到当前会话并刷新生效；credentials_save=把当前页所在域登录态（cookies+localStorage）存入凭据表；download_list=下载记录清单（limit=条数）；drag=真实鼠标拖拽（trusted 事件）：selector/ref 定位，distance=水平拖动像素；evaluate=在页面执行 JS 表达式并返回结果（expr 参数）；human_status=查询人是否在操作（10 秒内静默视为放手），非阻塞建议；kill_session=强杀指定浏览器会话（释放 profile 锁）；net_dump=读取最近网络响应（F12 Network）；keyword 过滤，body_index 回查响应体；net_wait=等待网络响应出现（提交后等结果接口）；keyword 必填，timeout 秒；ocr=识图验证码：selector/ref 页面内元素或 path 本地图片；profile_mode_delete=删除登录态档案；profile_mode_list=列出全部登录态档案；profile_mode_restore=还原登录态档案到 profile（建议先 close 再还原）；profile_mode_save=把当前 profile 整体打包为登录态档案（含缓存/IndexedDB）；record_video=录制页面操作为视频文件；resize=调整视口到画布浏览器节点显示区真实像素；scrollinfo=查询页面滚动位置/文档尺寸信息；scrollto=滚动到指定位置或元素；settings_get=读取浏览器引擎设置；settings_set=修改浏览器引擎设置（settings 键值对）；shot_element=元素级截图（验证码等小元素；ocr=true 顺带识别文本）；shot_jpeg=轻量 JPEG 帧截图（体积小、快，前端推帧用）；solve_captcha=组合动作：截图→OCR 识别→自动填入验证码；status=查询会话状态（轻量不排队，同会话直读防自锁）；stream_poll=画布实时流轮询：驱动一次 pump 并返回流帧签名；stream_start=启动 CDP screencast（画面变化主动推帧）；stream_stop=停止 CDP screencast 推流；touch_human=人机协作：前端在人操作时调用，刷新「人正在操作」时间戳；upload_file=向页面 file input 上传本地文件（path 必填）；viewsource=查看源代码：mode=raw 服务器原始 HTML / mode=dom 渲染后 DOM；forward=浏览器前进（配合 back 后退）；key=按键（Enter/Escape/Tab 等，key=键名）；reload=刷新当前页面；wheel=滚轮滚动（y=正数向下/负数向上，像素）；aria_snapshot=无障碍树快照（Playwright aria_snapshot 对标）：比行式 snapshot 更贴语义，；cdp=CDP 裸命令直通（browser-use 对标）：cmd=域名.方法，params=命令参数对象。；frames=列出当前页全部 frame（index/name/url），供 frame 参数指名用。；pdf=页面导出 PDF（Chromium 无头）：path 可选（默认落 tmp/browser_pdf/），；resilience_status=B5 会话韧性诊断（bravo 2026-12-06）：worker 心跳表 + 浏览器会话健康分。；route_mock=网络拦截 mock：mode=on 注册拦截（pattern 匹配 url，action=abort|fulfill，；stealth=stealth 开关：mode=on 注入指纹伪装 init 脚本（已开页面即时生效）；；storage=storage 读写清：domain=cookies|local|session；op=get|set|clear。；track_note=浏览器跟踪记录加备注（text=内容，session=跟踪名）；track_save=保存浏览器跟踪快照（session=跟踪名，默认 default）"
            },
            "url": {
              "type": "string",
              "description": "（open/goto）网址，可省略 https:// 自动补全"
            },
            "urls": {
              "type": "array",
              "items": { "type": "string" },
              "description": "（newtabs 批量开标签）网址数组，如 [\"baidu.com\",\"github.com\"]，最多30个"
            },
            "selector": {
              "type": "string",
              "description": "（click/type/fill）CSS 选择器，如 #kw、input[name='q']"
            },
            "ref": {
              "type": "string",
              "description": "（click/fill/snapshot 推荐方式）元素 ref，来自最近一次 goto/snapshot 返回的快照，如 e12。比猜 selector 更准更快；页面跳转后失效需重新 snapshot"
            },
            "text": {
              "type": "string",
              "description": "（type/fill）要输入的文本；（click）要点击的可见文字（与 selector 二选一）；（archive_site）本次存档备注"
            },
            "limit": {
              "type": "number",
              "description": "（map_site/archive_site）抓取链接上限，默认 500，最大 2000"
            },
            "mode": {
              "type": "string",
              "description": "动作子模式：（archive_site）write=追加合并落档（默认）/diff=只对比不落档；（dialogs）accept/dismiss/manual；（net_capture）on/off/status/list/clear；（tab_group）list/close/reload/close_others；（shadow_deep）tree/html/node；（vclick）save/匹配（缺省）"
            },
            "template": {
              "type": "string",
              "description": "（vclick）模板名：mode=save 时存入模板库；匹配时引用该模板"
            },
            "threshold": {
              "type": "number",
              "description": "（vclick）相似度阈值 0~1，默认 0.8；匹配不到可调低"
            },
            "rect": {
              "type": "array",
              "items": { "type": "number" },
              "description": "（vclick mode=save）裁剪区 [x,y,w,h]（当前视口截图内像素）"
            },
            "backend_node_id": {
              "type": "number",
              "description": "（shadow_deep mode=html/node）要回查 outerHTML/坐标 的后端节点 id（来自 shadow_deep tree 输出行的 backendNodeId=）"
            },
            "max_body_mb": {
              "type": "number",
              "description": "（net_capture mode=on）单响应体落盘封顶 MB，默认 5，超出截断存头部"
            },
            "keyword": {
              "type": "string",
              "description": "（net_capture）URL 过滤关键词：mode=on 时只落盘含该词的响应；list 时按词过滤清单"
            },
            "x": {
              "type": "number",
              "description": "（click）横坐标（像素，截图视口内），配合 y 用。元素定位困难时按坐标直接点"
            },
            "y": {
              "type": "number",
              "description": "（click）纵坐标（像素，截图视口内）；（scroll）滚动像素数，正数向下/负数向上"
            },
            "to": {
              "type": "string",
              "description": "（scroll）滚动目标：top=回顶部，bottom=到底部"
            },
            "key": {
              "type": "string",
              "description": "（press）按键名，如 Enter、Escape、Tab"
            },
            "script": {
              "type": "string",
              "description": "（eval）要执行的 JS 表达式，如 document.title"
            },
            "session": {
              "type": "string",
              "description": "会话名。【2026-10-02 默认每对话独立】：不传时自动用本对话专属会话 wb_c_<对话ID>（与工作台浏览器同一个 Chromium 实例，AI 操作实时显示在工作台画面里）。不同对话的会话完全隔离（独立标签组+独立登录态目录）。禁止显式传 'default'（会退回共享会话导致跨对话串台）；仅当你确实要跨对话共用时才显式传自定义会话名"
            },
            "wait_selector": {
              "type": "string",
              "description": "（open/goto 可选）CSS 选择器——页面等该元素出现才算加载完成，适合慢加载/懒渲染站，比整页超时更精准"
            },
            "frame": {
              "type": "string",
              "description": "（snapshot 可选）iframe 的 name/id——需要对跨域 iframe 内元素出快照时指定，默认主文档"
            },
            "headless": {
              "type": "boolean",
              "description": "是否无头模式（默认 true）。用户想亲眼看浏览器窗口时传 false"
            },
            "all": {
              "type": "boolean",
              "description": "（close）是否关闭所有会话"
            },
            "path": {
              "type": "string",
              "description": "（file）截图文件绝对路径，来自上一步返回的 screenshot 字段"
            },
            "text": {
              "type": "string",
              "description": "（track_note）跟踪备注内容；（track_save）本次快照备注"
            },
            "session": {
              "type": "string",
              "description": "跟踪对象名（track_save/track_note 用，默认 default；对应 public/项目记录/浏览器跟踪-<名>.md）"
            }
          },
          "required": ["action"]
        }
      }
    }
  }
});
