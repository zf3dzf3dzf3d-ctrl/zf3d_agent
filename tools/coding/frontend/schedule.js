// ========== schedule.js - Tool definition ==========
// 【2026-12-05 bravo·Shell执行与后台任务攻坚】同步后端 schedule.py 升级：
// 新增动作 restart/history/remove；新增参数 fail_threshold（连续失败自动熔断阈值，0=禁用）；
// 修正 auto_start 描述——后端 fix3#34 起对话层直传 auto_start 已无效（仅代码内置名单生效）。
window.Tools = window.Tools || { allTools: {} };
if (!window.Tools.allTools.schedule) {
    window.Tools.allTools.schedule = {
        type: 'function',
            function: {
                name: 'schedule',
                description: 'Run a shell command on a controlled schedule. Tasks can be stopped immediately, have a command timeout, and are limited to 10 concurrent tasks. Every run is recorded into a rolling execution history (last 20 runs: time/exit code/duration/output tail) queryable via action=history; tasks that fail N consecutive times auto-stop (fail_threshold, default 3, 0=disabled) with exponential backoff (doubling up to 30min) between failed runs. Supports two trigger modes: fixed interval, or cron expression (5-field vixie-cron syntax: minute hour dom month dow, supports * / steps, lists, ranges, month/day names like jan-dec/mon-fri, 0 or 7 = Sunday).',
                parameters: {
                    type: 'object',
                    properties: {
                        action: {
                            type: 'string',
                            enum: ['start', 'stop', 'restart', 'list', 'status', 'history', 'remove'],
                            description: 'start a task; stop a task; restart = stop+start reusing persisted config (fake-alive fix); list tasks; get one task status; history = rolling execution records of one task; remove = delete task definition entirely (auto-stops if running)'
                        },
                        name: {
                            type: 'string',
                            description: 'Unique task name; required for start, stop, restart, status, history, and remove'
                        },
                        code: {
                            type: 'string',
                            description: 'Shell command; required for start'
                        },
                        interval: {
                            type: 'number',
                            description: 'Delay between runs in seconds. Default 60; allowed range 0.5 to 86400.'
                        },
                        command_timeout: {
                            type: 'number',
                            description: 'Maximum duration of one command in seconds. Default 300; allowed range 1 to 3600.'
                        },
                        max_times: {
                            type: 'integer',
                            description: 'Maximum runs. 0 means repeat until stopped.'
                        },
                        fail_threshold: {
                            type: 'integer',
                            description: '【start 时有效】Consecutive-failure circuit breaker: task auto-stops after this many consecutive non-zero exits (any success resets the counter). Default 3; 0 disables. Preserved across restart.'
                        },
                        cron: {
                            type: 'string',
                            description: '【二轮新增】cron 表达式触发器（5 字段：分 时 日 月 周）。传入后 interval 失效，按 cron 精确触发；支持 */n 步进、a,b 列表、a-b 范围、月份/星期英文缩写（jan-dec/mon-sun）、0或7=周日；DOM 与 DOW 同时受限时按 vixie cron 语义取并集。非法表达式 start 直接拒绝（fail-closed）。示例：\"*/15 9-17 * * mon-fri\"=工作日 9-17 点每 15 分钟。'
                        },
                        output_tail_limit: {
                            type: 'number',
                            description: '【二轮新增】history 记录中 output_tail 的最大长度（字符数），默认 800，范围 100~20000。调大可看到更多失败现场输出。'
                        },
                        stop_on_success: {
                            type: 'boolean',
                            description: 'Stop after a command exits with code 0.'
                        },
                        stop_on_output: {
                            type: 'string',
                            description: 'Stop when command output contains this text.'
                        },
                        auto_start: {
                            type: 'boolean',
                            description: '【已废弃·传了也无效】后端 fix3#34 起对话层直传不再生效：重启自动续跑仅限代码内置白名单任务（_AUTOSTART_BUILTIN）。如需常驻任务请改代码名单，不要依赖此参数。'
                        }
                    },
                    required: ['action']
                }
            }
    };
}
