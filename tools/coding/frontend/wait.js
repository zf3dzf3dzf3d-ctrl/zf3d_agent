// ========== wait.js - 工具定义 ==========
// 朱峰智能体无限 6.3.0 - 智能等待 v2（charlie 2026-12-05 攻坚车道升级）
// 后端: tools/coding/backend/wait.py
// v2: sleep 经典兼容 + until_task 等后台任务 + until_file 等文件落盘

window.Tools = window.Tools || { allTools: {} };
if (!window.Tools.allTools['wait']) {
    window.Tools.allTools['wait'] = {
        type: 'function',
        function: {
            name: 'wait',
            description: '智能等待：sleep=延迟指定秒数（兼容旧用法）; until_task=等待 shell_bg 后台任务结束（完成即返回快照+增量输出，避免盲轮询）; until_file=等待文件出现/落盘（长构建产物、下载场景）。条件等待期间分段让出时间片，不阻塞服务器。',
            parameters: {
                type: 'object',
                properties: {
                    mode: {
                        type: 'string',
                        enum: ['sleep', 'until_task', 'until_file', 'until_output'],
                        description: 'sleep=经典睡眠（默认）; until_task=等后台任务结束; until_file=等文件落盘; until_output=等后台任务输出出现匹配模式（服务就绪检测，配 task_id+pattern，命中立即返回）'
                    },
                    seconds: {
                        type: 'number',
                        description: '(sleep) 要等待的秒数（支持小数，如 0.5）。默认 1 秒，最大 300 秒。'
                    },
                    task_id: {
                        type: 'string',
                        description: '(until_task 必填) shell_bg 后台任务 ID（bg_ 前缀）'
                    },
                    timeout: {
                        type: 'number',
                        description: '(until_task/until_file 可选) 最长等待秒数，默认 600，超时返回当前状态快照而非报错'
                    },
                    path: {
                        type: 'string',
                        description: '(until_file 必填) 要等待的文件路径（仅允许项目目录内或 TEMP 下）'
                    },
                    min_size: {
                        type: 'number',
                        description: '(until_file 可选) 文件最小字节数门控（如等下载完成设 min_size>0），默认 0'
                    },
                    pattern: {
                        type: 'string',
                        description: '(until_output 必填) 等待输出的匹配正则（不区分大小写），如 "listening on"、"Build complete"'
                    }
                }
            }
        }
    };
}
