// ========== replace_text.js - 工具定义 ==========
// 朱峰智能体无限 5.0.0 - 独立工具文件
// 自动生成自 4.1.8 tools.js（split_tools.js V3）
// 执行逻辑: tools/executor.js 中对应 case 分支

window.Tools = window.Tools || { allTools: {} };
if (!window.Tools.allTools['replace_text']) {
    window.Tools.allTools['replace_text'] = {
    
        type: 'function',
        function: {
            name: 'replace_text',
            description: '文件内查找替换文本，自动备份 .bak。支持单/多文件批量；三级匹配（精确→行尾归一→行尾空白容差）+hint_line 行号锚消歧+失败 difflib 智能诊断+undo_last 撤销最近一次编辑（编辑历史日志链）。',
            parameters: {
                type: 'object',
                properties: {
                    path: {
                        type: 'string',
                        description: '（单文件）文件路径'
                    },
                    paths: {
                        type: 'array',
                        items: { type: 'string' },
                        description: '（多文件）文件路径数组，批量替换多个文件中的相同文本'
                    },
                    old_text: {
                        type: 'string',
                        description: '要查找的旧文本（精确匹配）'
                    },
                    new_text: {
                        type: 'string',
                        description: '替换后的新文本'
                    },
                    all: {
                        type: 'boolean',
                        description: '是否替换所有匹配（true=全部替换，false=仅第一处，默认 true）'
                    },
                    backup: {
                        type: 'boolean',
                        description: '是否备份原文件为 .bak（默认 true）'
                    },
                    hint_line: {
                        type: 'number',
                        description: '（可选）行号提示锚：配合 read_lines 行号输出做读后编辑消歧。范围内唯一命中→按行号锚替换；多命中→报详单；未命中→报告漂移后真实位置，不误替换'
                    },
                    hint_ctx: {
                        type: 'number',
                        description: '（可选）hint_line 匹配窗口行数（默认2，即±2行）'
                    },
                    threshold: {
                        type: 'number',
                        description: '（可选·二期新增）模糊层相似度阈值 0.50~0.99（默认0.90）：唯一近似片段≥阈值才放行，多候选/低于阈值一律拒绝不误改。低阈值(0.5)宽松，高阈值保守'
                    },
                    fuzzy: {
                        type: 'boolean',
                        description: '（可选·二期新增）false=关闭模糊层只做精确/行尾容差匹配（保守模式；默认开启）'
                    },
                    atomic: {
                        type: 'boolean',
                        description: '（可选·二期新增·多文件）原子事务：全量预检→全部应用→任一失败逐文件回滚原字节，无半成品（对齐 Claude Code MultiEdit）'
                    },
                    undo_last: {
                        type: 'boolean',
                        description: '（可选·三期）true=撤销该文件最近一次成功编辑（恢复到编辑前字节级状态），传 path 或 paths；与替换动作互斥，优先执行。每次编辑自动登记编辑历史日志（backup=True 时可撤销），二次撤销撤销上上次'
                    }
                },
                required: ['old_text', 'new_text']
            }
        }
    };
}
