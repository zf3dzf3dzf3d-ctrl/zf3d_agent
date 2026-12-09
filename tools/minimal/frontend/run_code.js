// ========== run_code.js - 工具定义 ==========
// 朱峰智能体无限 5.0.0 - 独立工具文件
// 自动生成自 4.1.8 tools.js（split_tools.js V3）
// 执行逻辑: tools/executor.js 中对应 case 分支

window.Tools = window.Tools || { allTools: {} };
if (!window.Tools.allTools['run_code']) {
    window.Tools.allTools['run_code'] = {
    
        type: 'function',
        function: {
            name: 'run_code',
            description: (function(){
                // 运行时自动检测服务端执行环境，不写死
                var ua = (navigator.userAgent || '') + ' ' + (navigator.platform || '');
                var isWin = /win/i.test(ua);
                var isMac = /mac/i.test(ua) && !isWin;
                var env = isWin ? 'Windows，cmd/PowerShell 环境' : (isMac ? 'macOS，zsh/bash 环境' : 'Linux，bash 环境');
                var warn = isWin
                    ? '不要使用 Unix 命令（ls/grep/cat/rm 等），请用 Windows 命令（dir/findstr/type/del 等）。'
                    : '请使用对应的 Unix 命令（ls/grep/cat/rm 等）。';
                return '运行 shell 命令，返回 stdout/stderr/exit_code。code 单段，codes 数组批量。【执行环境已由程序自动检测：' + env + '】' + warn + '【效率提示】读文件请用 read_file/read_lines，列目录用 tree_dir，搜内容用 search_in_files——这些专用工具更快、结果结构化且省 token，仅当专用工具无法完成时才用 run_code。';
            })(),
            parameters: {
                type: 'object',
                properties: {
                    code: {
                        type: 'string',
                        description: 'shell 命令（与 codes 二选一）'
                    },
                    timeout: {
                        type: 'integer',
                        description: '超时秒数（5~600，默认 120；低于 5 按 5 计、高于 600 按 600 计）。长命令（构建/测试/安装依赖）建议显式传大值如 300。超时先发优雅终止信号并给宽限期（约 3~10s）收割部分输出（partial_output），宽限内未退才强杀进程树；结果标记 timed_out:true + timeout_after_ms，宽限内退出另有 grace_hit:true'
                    },
                    codes: {
                        type: 'array',
                        items: {
                            type: 'object',
                            properties: {
                                code: {
                                    type: 'string',
                                    description: '要执行的 shell 命令'
                                },
                                timeout: {
                                    type: 'integer',
                                    description: '本条命令超时秒数（5~600，默认 120），优先于顶层 timeout；超时行为同顶层（优雅信号+宽限收割 partial_output，再强杀，标记 timed_out）'
                                }
                            },
                            required: ['code']
                        },
                        description: '批量代码数组（与 code 二选一）'
                    }
                }
            }
        }
    };
}
