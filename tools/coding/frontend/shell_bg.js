// ========== shell_bg.js - 工具定义 ==========
// 朱峰智能体无限 6.3.0 - 后台 Shell 任务会话管理（charlie 2026-12-05 攻坚车道）
// 后端: tools/coding/backend/shell_bg.py

window.Tools = window.Tools || { allTools: {} };
if (!window.Tools.allTools['shell_bg']) {
    window.Tools.allTools['shell_bg'] = {
        type: 'function',
        function: {
            name: 'shell_bg',
            description: '后台 Shell 任务会话管理：把长命令（构建/训练/长测试套件/批量下载）转入后台执行，立即返回 task_id，不占用 run_code 并发槽；之后可增量收割输出、随时终止。安全闸与 run_code 同口径（危险命令一律拦截）。',
            parameters: {
                type: 'object',
                properties: {
                    action: {
                        type: 'string',
                        enum: ['start', 'poll', 'read', 'kill', 'list', 'gc', 'restore'],
                        description: 'start=启动后台任务并返回 task_id（含 suggested_timeout 自适应超时建议）; poll=增量读取新输出+状态快照(推荐循环用); read=读取累积输出(mode=grep正则检索/tail_n最后N行/tail最新/head开头); kill=终止任务进程树(interrupted/timeout残留树也可清理); list=列出全部任务(含重启恢复的interrupted); gc=清理已完成任务; restore=查看重启后会话恢复状态'
                    },
                    cmd: {
                        type: 'string',
                        description: '(start 必填) 要后台执行的 shell 命令'
                    },
                    task_id: {
                        type: 'string',
                        description: '(poll/read/kill 必填) 后台任务 ID，来自 start 返回（bg_ 前缀）'
                    },
                    max_duration: {
                        type: 'number',
                        description: '(start 可选) 单任务最长运行秒数，默认 1800（30分钟），范围 10~7200，超时自动杀进程树'
                    },
                    mode: {
                        type: 'string',
                        enum: ['tail', 'head', 'grep', 'tail_n'],
                        description: '(read 可选) tail=取最新输出（默认，最有价值）; head=取开头输出; grep=正则检索全量输出（配 pattern，返回匹配行+行号，上限200行）; tail_n=取最后N行（配 n，默认50）'
                    },
                    pattern: {
                        type: 'string',
                        description: '(read mode=grep 必填) 正则表达式（不区分大小写）'
                    },
                    n: {
                        type: 'number',
                        description: '(read mode=tail_n 可选) 取最后 N 行，默认 50，上限 2000'
                    }
                },
                required: ['action']
            }
        }
    };
}
