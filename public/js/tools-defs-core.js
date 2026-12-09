// ========== tools-defs-core.js ==========
// 拆分自 tools-definitions.js，注册进 window.ToolDefinitions（见 tools-defs-registry.js）
window.registerToolDefs({
  tools: {
    "task_complete": {
      "type": "function",
      "function": {
        "name": "task_complete",
        "description": "结束任务并给用户最终消息。调用后 Agent 循环终止。message 就是给用户的最终答复（以“✅ 任务完成”消息展示）：写清结论、改动内容和涉及文件。调用本工具的那一轮不要再在正文里重复输出答案或总结。",
        "parameters": {
          "type": "object",
          "properties": {
            "success": {
              "type": "boolean",
              "description": "任务是否成功完成。true=成功，false=失败"
            },
            "message": {
              "type": "string",
              "description": "最终消息，即给用户的完整答复（以“✅ 任务完成”形式展示）。成功时写清结论、修改内容和文件，失败时说明原因。不要在调用同轮的正文里重复这些内容。"
            },
            "scope": {
              "type": "string",
              "enum": [
                "当前任务",
                "剩余计划"
              ],
              "description": "完成范围。\"当前任务\"=只完成了本次任务（默认）；\"剩余计划\"=已实际完成后续全部交付，整个计划结束。"
            },
            "selfCheck": {
              "type": "boolean",
              "description": "AI 轻量自验收（git 双快照对比）。默认 true。收尾前先自查：起点快照与终点快照的差距会返回给你，若差距与声称的改动不符（如无差距/多了无关改动），请在 message 中说明或先修正再交付。"
            }
          },
          "required": [
            "success",
            "message"
          ]
        }
      }
    },
    "switch_tool_category": {
      "type": "function",
      "function": {
        "name": "switch_tool_category",
        "description": "切换工具分类。传入空字符串可查看所有分类。",
        "parameters": {
          "type": "object",
          "properties": {
            "category": {
              "type": "string",
              "description": "要切换到的分类名称。传入空字符串或省略时返回所有可用分类列表。"
            }
          },
          "required": []
        }
      }
    },
    "ask_user": {
      "type": "function",
      "function": {
        "name": "ask_user",
        "description": "向用户提问并等待回答，暂停 Agent 循环。简单模式只传 question；表单模式传 question+fields 数组（支持 text/select/radio/checkbox）。",
        "parameters": {
          "type": "object",
          "properties": {
            "question": {
              "type": "string",
              "description": "要问用户的问题或需要用户提供的内容说明"
            },
            "fields": {
              "type": "array",
              "description": "（表单模式，可选）多字段表单数组，每项 {type, label, name, options, placeholder, default, required}。type: text/select/radio/checkbox；name 为返回值 key；options 仅 select/radio/checkbox 用。未传 fields 则为单行文本输入。",
              "items": {
                "type": "object",
                "properties": {
                  "type": {
                    "type": "string",
                    "enum": [
                      "text",
                      "select",
                      "radio",
                      "checkbox"
                    ],
                    "description": "字段类型：text=单行文本，select=下拉选择，radio=单选，checkbox=多选"
                  },
                  "label": {
                    "type": "string",
                    "description": "字段显示名称"
                  },
                  "name": {
                    "type": "string",
                    "description": "字段标识（用作返回值中的 key），省略时自动为 field1, field2..."
                  },
                  "options": {
                    "type": "array",
                    "description": "选项列表（select/radio/checkbox 类型用），每项可为字符串或 {value, label} 对象",
                    "items": {}
                  },
                  "placeholder": {
                    "type": "string",
                    "description": "输入提示文字（text/select 类型用）"
                  },
                  "default": {
                    "description": "默认值（radio 传字符串，checkbox 传字符串数组）"
                  },
                  "required": {
                    "type": "boolean",
                    "description": "是否必填，默认 true"
                  }
                },
                "required": [
                  "type",
                  "label"
                ]
              }
            }
          },
          "required": [
            "question"
          ]
        }
      }
    },
    "read_file": {
      "type": "function",
      "function": {
        "name": "read_file",
        "description": "读取文本文件。path 读单个，paths 数组读多个。返回内容及元信息。注意：同一文件读过且未变更时会被拦截（返回🔁提示不回正文），请直接使用上下文已有内容；确认文件已被修改或必须重读时传 force: true。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "文件路径（读单文件时用）"
            },
            "paths": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "多文件路径数组（与 path 二选一）"
            },
            "max_chars": {
              "type": "integer",
              "description": "最多读取字符数，默认8000"
            },
            "force": {
              "type": "boolean",
              "description": "文件未变更时的强制重读（默认 false 被拦截）。仅在确认文件已修改或确有必要重读时使用"
            }
          },
          "required": []
        }
      }
    },
    "read_lines": {
      "type": "function",
      "function": {
        "name": "read_lines",
        "description": "按行读取文件，适配中文编码。支持行范围(start/end)、统计行数(num)、关键词筛选(contains)。注意：单次至少读 50 行（end-start>=50），或用 paths 一次读多个文件；禁止连续多次小范围读同一文件。批量收集信息优先用 run_code 脚本。同一文件读过且未变更时会被拦截（返回🔁提示不回正文），确认文件已被修改或必须重读时传 force: true。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "文件路径（单文件时用）"
            },
            "paths": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "（多文件）文件路径数组，批量读取多个文件的指定行（与 path 二选一）"
            },
            "start": {
              "type": "integer",
              "description": "起始行号（从 1 开始），默认 1"
            },
            "end": {
              "type": "integer",
              "description": "结束行号，省略则读到文件末尾"
            },
            "num": {
              "type": "boolean",
              "description": "true 时仅统计总行数，不返回内容"
            },
            "contains": {
              "type": "string",
              "description": "筛选包含该关键词的行（与行范围二选一，优先于行范围）"
            },
            "force": {
              "type": "boolean",
              "description": "文件未变更时的强制重读（默认 false 被拦截）。仅在确认文件已修改或确有必要重读时使用"
            }
          },
          "required": [
            "path"
          ]
        }
      }
    },
    "write_file": {
      "type": "function",
      "function": {
        "name": "write_file",
        "description": "写入文本文件，已存在则备份 .bak。path+content 单文件，files 数组批量写。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "文件路径（单文件时用）"
            },
            "content": {
              "type": "string",
              "description": "文件内容（单文件时用）"
            },
            "files": {
              "type": "array",
              "description": "批量文件数组，每项 {path, content}"
            }
          },
          "required": []
        }
      }
    },
    "run_code": {
      "type": "function",
      "function": {
        "name": "run_code",
        "description": (function(){
            // 运行时自动检测服务端执行环境，不写死
            var ua = (navigator.userAgent || '') + ' ' + (navigator.platform || '');
            var isWin = /win/i.test(ua);
            var isMac = /mac/i.test(ua) && !isWin;
            var env = isWin ? 'Windows，cmd/PowerShell 环境' : (isMac ? 'macOS，zsh/bash 环境' : 'Linux，bash 环境');
            var warn = isWin
                ? '不要使用 Unix 命令（ls/grep/cat/rm 等），请用 Windows 命令（dir/findstr/type/del 等）。'
                : '请使用对应的 Unix 命令（ls/grep/cat/rm 等）。';
            return '运行 shell 命令，返回 stdout/stderr/exit_code。code 单段，codes 数组批量。【执行环境已由程序自动检测：' + env + '】' + warn;
        })(),
        "parameters": {
          "type": "object",
          "properties": {
            "code": {
              "type": "string",
              "description": "shell 命令（与 codes 二选一）"
            },
            "timeout": {
              "type": "integer",
              "description": "保留参数"
            },
            "background": {
              "type": "boolean",
              "description": "true=后台执行：立即返回 job_id（state=queued/running），不阻塞会话。用 job_output 读输出流、job_wait 等完成、job_kill 终止；job 元数据落 private/db/jobs/ 持久化，服务器重启后 job_output/job_wait 仍可续接读取。适合长任务（构建/批量/训练）；仅 code 单段时生效"
            },
            "codes": {
              "type": "array",
              "items": {
                "type": "object",
                "properties": {
                  "code": {
                    "type": "string",
                    "description": "要执行的 shell 命令"
                  },
                  "timeout": {
                    "type": "integer",
                    "description": "保留参数"
                  }
                },
                "required": [
                  "code"
                ]
              },
              "description": "批量代码数组（与 code 二选一）"
            }
          }
        }
      }
    },
    "replace_text": {
      "type": "function",
      "function": {
        "name": "replace_text",
        "description": "精确替换文件文本，自动备份 .bak。默认要求 old_text 仅匹配一处；多处替换必须显式传 all: true。支持单/多文件。传 udiff 可用标准 unified diff(git diff) 宽容应用整块变更（exact→norm→窗口消歧→flex 四级锚定，任一 hunk 失败整体拒绝不落盘）。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "（单文件）文件路径"
            },
            "paths": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "（多文件）文件路径数组，批量替换多个文件中的相同文本"
            },
            "old_text": {
              "type": "string",
              "description": "要查找的旧文本（精确匹配）"
            },
            "new_text": {
              "type": "string",
              "description": "替换后的新文本"
            },
            "udiff": {
              "type": "boolean",
              "description": "（可选）true=启用 unified diff 通道：diff 文本放 diff 参数（或 udiff 传字符串），按 hunk 宽容应用。适合大块多处结构化变更，比多次 S/R 更原子。"
            },
            "diff": {
              "type": "string",
              "description": "（udiff=true 时必填）标准 unified diff / git diff 文本。@@ 行号仅作参考——上下文行精确锚定优先，行号漂移自动自愈。"
            },
            "all": {
              "type": "boolean",
              "description": "是否替换所有匹配（默认 false）。old_text 匹配多处时必须显式传 true，否则不会修改文件。"
            },
            "backup": {
              "type": "boolean",
              "description": "是否备份原文件为 .bak（默认 true）"
            },
            "threshold": {
              "type": "number",
              "description": "（可选）flex 锚定的 context 行一致率阈值（0.50~0.99，默认 0.88）。"
            },
            "lint_policy": {
              "type": "string",
              "description": "（可选）编辑成功后的语法反思门策略：warn（默认，语法破损只告警不拦截）| auto_rollback（语法破损自动回滚本次编辑，文件恢复原字节）。语法门只检 py/js，其他类型永不拦截。"
            }
          },
          "required": [
            "old_text",
            "new_text"
          ]
        }
      }
    },
    "tree_dir": {
      "type": "function",
      "function": {
        "name": "tree_dir",
        "description": "树形显示目录内容，排除 node_modules/.git 等。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "（单目录）目录路径"
            },
            "paths": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "（多目录）目录路径数组"
            },
            "max_depth": {
              "type": "integer",
              "description": "最大遍历深度（默认 3）"
            },
            "show_files": {
              "type": "boolean",
              "description": "是否显示文件（默认 true，false 则只显示目录）"
            }
          },
          "required": []
        }
      }
    },
    "find_files": {
      "type": "function",
      "function": {
        "name": "find_files",
        "description": "按 glob 模式查找文件，如 **/*.py。可按扩展名过滤。",
        "parameters": {
          "type": "object",
          "properties": {
            "pattern": {
              "type": "string",
              "description": "glob 模式，如 **/*.py、*.json、src/**/*.ts"
            },
            "path": {
              "type": "string",
              "description": "（单目录）搜索根目录（默认当前目录）"
            },
            "paths": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "（多目录）搜索根目录数组"
            },
            "max_results": {
              "type": "integer",
              "description": "最大返回文件数（默认 50）"
            },
            "file_type": {
              "type": "string",
              "description": "按扩展名过滤，如 .py 或 .js"
            }
          },
          "required": [
            "pattern"
          ]
        }
      }
    },
    "search_in_files": {
      "type": "function",
      "function": {
        "name": "search_in_files",
        "description": "在文件内容中搜索关键词/正则。支持多文件/目录，上下文行显示。",
        "parameters": {
          "type": "object",
          "properties": {
            "keyword": {
              "type": "string",
              "description": "搜索关键词或正则表达式"
            },
            "path": {
              "type": "string",
              "description": "（单个）文件或目录路径"
            },
            "paths": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "（多个）文件或目录路径数组"
            },
            "regex": {
              "type": "boolean",
              "description": "是否将关键词作为正则表达式（默认 false）"
            },
            "case_insensitive": {
              "type": "boolean",
              "description": "是否不区分大小写（默认 false）"
            },
            "max_results": {
              "type": "integer",
              "description": "最大返回匹配数（默认 30）"
            },
            "context_lines": {
              "type": "integer",
              "description": "每个匹配显示几行上下文（默认 1）"
            },
            "file_type": {
              "type": "string",
              "description": "按扩展名过滤搜索文件，如 .py"
            }
          },
          "required": [
            "keyword"
          ]
        }
      }
    },
    "file_info": {
      "type": "function",
      "function": {
        "name": "file_info",
        "description": "获取文件/目录信息：大小、时间、行数等。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "（单个）文件或目录路径"
            },
            "paths": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "（多个）文件或目录路径数组"
            }
          },
          "required": []
        }
      }
    },
    "move_file": {
      "type": "function",
      "function": {
        "name": "move_file",
        "description": "移动/重命名文件目录。支持批量，自动创建父目录。",
        "parameters": {
          "type": "object",
          "properties": {
            "src": {
              "type": "string",
              "description": "（单文件）源文件路径"
            },
            "dst": {
              "type": "string",
              "description": "（单文件）目标路径"
            },
            "moves": {
              "type": "array",
              "items": {
                "type": "object",
                "properties": {
                  "src": {
                    "type": "string",
                    "description": "源路径"
                  },
                  "dst": {
                    "type": "string",
                    "description": "目标路径"
                  }
                }
              },
              "description": "（批量）移动数组，每项 {src, dst}"
            },
            "overwrite": {
              "type": "boolean",
              "description": "目标已存在时是否覆盖（默认 false）"
            }
          },
          "required": []
        }
      }
    },
    "project_record": {
      "type": "function",
      "function": {
        "name": "project_record",
        "description": "项目记录管理（存于「private/记忆/」.md 隐私目录，HTTP 不可直读）。list/read/write/append/search/delete，名称自动补 .md。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": [
                "list",
                "read",
                "write",
                "append",
                "search",
                "delete"
              ],
              "description": "操作类型：list=列出所有记录，read=读取记录内容，write=创建/覆盖记录，append=追加内容，search=搜索关键词，delete=删除记录"
            },
            "name": {
              "type": "string",
              "description": "记录名称（自动补 .md 后缀）。list 和 search 操作可省略。read 支持多个名称用逗号分隔（与 names 二选一）"
            },
            "names": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "（read 操作）多个记录名称数组，批量读取多条记录（与 name 二选一）"
            },
            "content": {
              "type": "string",
              "description": "写入或追加的内容（write/append 操作时使用）"
            },
            "keyword": {
              "type": "string",
              "description": "搜索关键词（search 操作时使用）"
            }
          },
          "required": [
            "action"
          ]
        }
      }
    },
    "capability_tree": {
      "type": "function",
      "function": {
        "name": "capability_tree",
        "description": "能力进化树管理（落 private/db/zf3d_canvas.db 三表 capability/capability_link/emergence_event，渲染落 public/canvas/进化树/）。主干单线常显，网状关系(link)默认隐·按需点亮。actions：seed=播种子根节点,add=加子节点(parent_id),evidence=给节点补证据(clarity上升),link=建跨枝关系(src/dst,默认隐),modify=改节点(移动/改名),query=读回全部节点,render=产出 viewer 用的 tree.json 并返回可打开的 url,reset=清空；P1：move=拖拽回写坐标/改父(防成环),context=读节点祖先+兄弟+子(供AI防跑偏),emerge=侦测候选入库(开关off跳过),emerge_pending=待确认列表,confirm/reject=采纳(加clarity)/驳回,switch=侦测开关on/off/toggle。subject_type/subject_id 用于隔离不同树(默认 project)。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": ["seed","add","evidence","link","modify","query","render","reset","move","context","emerge","emerge_pending","confirm","reject","switch"],
              "description": "操作类型"
            },
            "subject_type": { "type": "string", "description": "归属类型，默认 project" },
            "subject_id": { "type": "string", "description": "归属标识（区分不同树），如 demo-proj" },
            "text": { "type": "string", "description": "节点文字（seed/add 必填）" },
            "parent_id": { "type": "integer", "description": "父节点 id（add/modify 用）" },
            "id": { "type": "integer", "description": "目标节点 id（evidence/modify 用）" },
            "clarity": { "type": "number", "description": "清晰度 0~1（seed/add 初值、modify 改值）" },
            "delta_clarity": { "type": "number", "description": "evidence 时 clarity 的增量" },
            "status": { "type": "string", "description": "节点状态：seed/sprout/grow/branch/bloom" },
            "icon": { "type": "string", "description": "节点图标（emoji）" },
            "kind": { "type": "string", "description": "节点类型 或 link 关系类型(depend等)" },
            "binds": { "type": "string", "description": "节点绑定（挂接已有 skill/tool）" },
            "src": { "type": "integer", "description": "link 起点节点 id" },
            "dst": { "type": "integer", "description": "link 终点节点 id" },
            "detail": { "type": "string", "description": "evidence 事件备注" },
            "file": { "type": "string", "description": "render 输出文件名(不含后缀)，默认 subject_id" },
            "title": { "type": "string", "description": "render 树标题" },
            "positions": { "type": "array", "description": "move 用：[{id,x,y,parent_id?}] 批量坐标/改父回写（拖拽级联，整棵子树一起挪）" },
            "cap_id": { "type": "integer", "description": "emerge/confirm 目标能力节点 id" },
            "event_id": { "type": "integer", "description": "confirm/reject 涌现候选事件 id" },
            "state": { "type": "string", "description": "switch 侦测开关：on/off/toggle" }
          },
          "required": ["action"]
        }
      }
    },
    "analyze_project": {
      "type": "function",
      "function": {
        "name": "analyze_project",
        "description": "项目分析工具。扫描项目目录结构，识别入口文件、顶层目录、路由/接口，自动生成 mermaid 流程图，并把完整分析结果存入共享上下文池（全局共享，不按对话隔离），供流程图每个节点和任意对话通过 read_shared_context 共同读取。actions：analyze=执行分析（可选 root 相对目录、max_depth），status=查询是否已有分析结果。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": ["analyze", "status"],
              "description": "操作类型：analyze=分析当前项目并生成流程图+写入共享池，status=查询池中是否已有分析"
            },
            "root": {
              "type": "string",
              "description": "要分析的相对目录（默认项目根目录）"
            },
            "max_depth": {
              "type": "integer",
              "description": "目录遍历最大深度（默认 6，最大 10）"
            }
          },
          "required": ["action"]
        }
      }
    },
    "pin_datasource": {
      "type": "function",
      "function": {
        "name": "pin_datasource",
        "description": "数据中心：把外站页面上的某个数值（股票价/余额/浏览量等）钉成终身数据卡片，复用浏览器登录态自动抓取。用户说「帮我盯着XX网站上的XX数字」时用本工具。先用 browser_control 打开页面找到目标数值的 CSS 选择器，再 op=add 钉取；op=list 查看已有卡片，op=refresh 立即抓值，op=delete 删除。数据卡片展示在工作台面板「数据」标签页。",
        "parameters": {
          "type": "object",
          "properties": {
            "op": {
              "type": "string",
              "enum": ["list", "add", "refresh", "delete"],
              "description": "操作：list=列出卡片，add=新增钉取（需 title/url/selector），refresh=立即抓取（需 id），delete=删除（需 id）"
            },
            "project": {
              "type": "string",
              "description": "项目标识（默认 default，按项目隔离）"
            },
            "id": {
              "type": "string",
              "description": "卡片 id（refresh/delete 时必填，可从 list 获得）"
            },
            "title": {
              "type": "string",
              "description": "卡片名称（add 必填，如「贵州茅台-股价」）"
            },
            "url": {
              "type": "string",
              "description": "目标页面地址（add 必填，http/https）"
            },
            "selector": {
              "type": "string",
              "description": "目标数值的 CSS 选择器（add 必填，可用 browser_control snapshot 查得）"
            },
            "attr": {
              "type": "string",
              "description": "取值方式：text=文本（默认），html=HTML，或任意属性名（如 href/content）"
            }
          },
          "required": ["op"]
        }
      }
    },
    "read_shared_context": {
      "type": "function",
      "function": {
        "name": "read_shared_context",
        "description": "读取共享上下文池。analyze_project 等工具写入的全局共享数据（不按对话隔离，流程图所有节点、所有对话都可读）。key 目前支持 project_analysis（项目分析结果）。part 可选 summary=摘要（默认）、mermaid=流程图、files=文件列表、routes=路由列表、all=全部。limit 限制列表返回条数（默认 200，最大 1000）。",
        "parameters": {
          "type": "object",
          "properties": {
            "key": {
              "type": "string",
              "enum": ["project_analysis"],
              "description": "要读取的数据键（默认 project_analysis）"
            },
            "part": {
              "type": "string",
              "enum": ["summary", "mermaid", "files", "routes", "all"],
              "description": "读取哪部分（默认 summary）"
            },
            "limit": {
              "type": "integer",
              "description": "列表类数据的最大返回条数（默认 200，最大 1000）"
            }
          },
          "required": []
        }
      }
    },
    "task_list": {
      "type": "function",
      "function": {
        "name": "task_list",
        "description": "任务清单管理。create/show/update/add/delete；状态 pending/in_progress/completed/skipped。强制规则：预计 3 个以上工具调用的任务必须先 create 清单；每项开始置 in_progress、完成置 completed，全部完成后才调 task_complete。面板实时展示进度。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": [
                "create",
                "show",
                "update",
                "add",
                "delete"
              ],
              "description": "操作类型：create=创建新清单，show=展示清单（不传 id 则列出全部），update=更新任务状态，add=向已有清单添加任务，delete=删除任务或整个清单"
            },
            "title": {
              "type": "string",
              "description": "任务清单标题（create 时必填）或新任务标题（add 时必填）"
            },
            "tasks": {
              "type": "array",
              "description": "（create 时）任务列表，每项可为字符串（任务名）或对象 {title, status, detail}",
              "items": {}
            },
            "id": {
              "type": "string",
              "description": "任务清单ID（show/update/add/delete 时需传入，创建时生成的 tl_ 开头的ID）"
            },
            "task_id": {
              "type": "integer",
              "description": "（update/delete 时）任务序号，如 1、2、3"
            },
            "task_ids": {
              "type": "array",
              "description": "（update 批量时可选）任务序号数组，如 [1,2,3]——一次调用把多个任务标为同一状态，替代逐个 update，省步数；优先于 task_id",
              "items": {
                "type": "integer"
              }
            },
            "status": {
              "type": "string",
              "enum": [
                "pending",
                "in_progress",
                "completed",
                "skipped"
              ],
              "description": "（update 时）新状态"
            },
            "detail": {
              "type": "string",
              "description": "（update 时可选）任务备注/详情"
            }
          },
          "required": [
            "action"
          ]
        }
      }
    },
    "get_tool_result": {
      "type": "function",
      "function": {
        "name": "get_tool_result",
        "description": "查回因超出保留数被替换为[已丢弃]的工具结果原文存档。get=按 ID 查单条，list=列出存档。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": [
                "get",
                "list"
              ],
              "description": "操作类型：get=按ID查回单条原文（需传id），list=列出所有存档摘要（不传id时默认list）"
            },
            "id": {
              "type": "integer",
              "description": "要查回的存档ID（action=get时必传，可通过action=list先查看有哪些ID）"
            },
            "ids": {
              "type": "array",
              "items": { "type": "integer" },
              "description": "批量查回多个存档ID（action=get 时可选，复数用法，与 id 二选一）"
            }
          },
          "required": []
        }
      }
    },
    "collab": {
      "type": "function",
      "function": {
        "name": "collab",
        "description": "多路协作报话（👥协作师小组专用：组内多个 AI 窗互相播报进展，防止各干各的卡死；也是 AGI 失忆自救通道）。【协作文化·不死板】协作是流动的：早期/干活途中/结尾任何时刻都可以 say(to=) 定向邀请同伴「来看看」（围观不必等收尾）、note 便签召唤全组围观、发现同伴卡住就地 inject 插手帮忙、新人随时 join 入伙——插手不必等邀请函，围观不必等交卷。action 全集：say=报话播报（≤2000字只播结论不提问；每轮至多1条每分钟至多3条；to=代号定向单人；need_ack=false 通知类不要求回执；msg_type/severity 助排错）；ack=收到回执（要点复诵；标【需回执】的 say 和定向插话必须回，插话带 ref）；inject=定向插话（配合 to，强制唤醒对方并等真实回馈）；review=互审核（配合 target+verdict，fail 必附原因）——有交付物时交付前同伴必须互审通过；done=完成上报（text=做到了什么+产物在哪，有交付物须同伴审过；组任务本身没有任何可审之物时——纯打招呼/在线报到/链路连通确认——不必发审票，直接 done，系统按组任务原文自动判定，无交付物即免审放行并留痕）；collect=拉全组done账本汇总（收口用）；set_ear=调整旁听挡位（level=0 关耳/1 提要）；status=查看小组现状（成员/挡位/回执实况/互审状态）；peek=轻量瞄一眼（成员状态行+便签+未回应插话数，动笔前先瞄）；note=公共便签（全组可见，他人 hear 顺便看到）；ack_ear=耳令牌per-lane回执（token 原样回传）；wakeup=唤醒（组停未完成时重组开闸；to=代号可只拉活该成员的对话窗）；groups=列出全部活组（失忆自查入口，team/codename 可空）；join=加入活组（自主扩员/身份重建：签发耳令牌+全组广播入组通告）；duties=只读查本人未清义务清单（任意时刻）；standby=收口后登记待命（done 保留、通道保持，同伴 inject 经 monitor 拉回场）。【失忆自救口诀·重启/上下文压缩后必读】协议头丢了别慌三步走：① collab(action=groups) 列出全部活组（无需 team/codename）→ ② 从 task 认出自己的组 → ③ collab(action=join, team=组id, codename=你的代号) 重签耳令牌重建身份（原代号=回归重生，新代号=新队友入伙）。纪律：say 只写「我做到了什么/我要转向什么」，不提问；team/codename 除 groups 外必须原样抄自协议头。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": ["say", "ack", "inject", "review", "done", "status", "set_ear", "collect", "ack_ear", "wakeup", "note", "unpin", "peek", "groups", "join", "duties", "standby", "create", "history", "health", "gc", "task_add", "task_claim", "task_report", "task_review", "task_board", "spawn", "leave"],
              "description": "say=报话播报（可定向/可免回执/可带类型级别）；ack=收到回执（要点复诵，收到插话须带 ref）；inject=定向插话（配合 to，强制唤醒对方）；review=互审核（配合 target+verdict，有交付物时交付前同伴必须互审通过）；done=完成任务后上报结论（配合 text；有交付物须同伴审过；纯打招呼/在线报到/链路连通确认这类无交付物任务直接 done，系统自动判定免审并留痕，不必发审票）；status=查看小组现状（含回执/互审实况）；set_ear=调整旁听挡位（配合 level）；collect=拉取全组 done 账本汇总（收口用）；note=公共便签（配合 text；pin=true 钉上黑板钉区）；unpin=挪钉解钉（配合 nid，任何在场成员可挪过时钉）；ack_ear=耳令牌回执（配合 token）；wakeup=唤醒重组/拉人上线（配合 peers 或 to）；peek=轻量瞄一眼全组状态（含黑板钉区 pins+每人最近交付 done_briefs，动笔前先瞄，全景细查用 status）；groups=列出全部活组（失忆自查：team/codename 可空）；join=加入活组/扩员/身份重建（配合 team+codename+note，自动签发耳令牌并全组广播）；duties=只读查本人未清义务（未回应插话/待命提醒，任意时刻可查）；standby=done 后登记待命不脱网（done 保留通道保持，返回未清义务清单，同伴 inject 经 monitor 拉回场）；create=对话内直接建组（task 必填，team/codename 可空自动生成，同 id 幂等）；history=读协作档案（team 给了读该组尾部 limit 行默认80钳10~400，team 空列全部档案组——新协作师上手第一入口）；health=协作通道体检（只读诊断）；gc=组档案清理（mode 缺省 ghost=清幽灵空壳组；mode=done 清已完结组须带 team_ids 点名；mode=lifecycle 清 TTL过期/全员终态超24h/working假死超2h组；confirm=true 才真删，false 只报告）；task_add/task_claim/task_report/task_review/task_board=组内任务五件套（加任务/认领/汇报/审核/看板）；spawn=活组扩员+n（返回新成员协议头 spawn_cmd，配合 n/codenames/note；自治规则：活多人手不够时任何在场成员可随时自动加人不必请示，单次≤10）；leave=交接退场-n（配合 target 点名队友，handoff=交接一句话广播全组；自治规则：自己没活时先 note 总结保存重要结论再 leave 退场关窗减员，加人+减人闭环）"
            },
            "team": {
              "type": "string",
              "description": "组 id——原样抄自你对话开头的协作协议头（如 collab_1795487345210_df3d），不要自己编造；groups 动作可空"
            },
            "codename": {
              "type": "string",
              "description": "本窗在组内的代号——原样抄自协议头（北约音标池 alpha…zulu04 共 30 席之一），填错等于替别人发言；groups 动作可空"
            },
            "text": {
              "type": "string",
              "description": "say=播报内容（≤2000字不提问）；ack=「收到：<要点复诵≤200字>」；inject=插话内容（≤1000字）；done=完成结论（做到了什么+产物在哪，≤4000字）"
            },
            "level": {
              "type": "integer",
              "description": "set_ear 的旁听挡位：0=关耳（不收组内消息），1=提要（默认，只收 say 摘要）"
            },
            "to": {
              "type": "string",
              "description": "定向同伴代号（组内任一在场同伴代号）：say(to=bravo)=只有 bravo 听到；inject(to=bravo)=插话进 bravo 对话并强制唤醒他；wakeup(to=)=只拉活该成员；review(target=) 用 target 字段"
            },
            "need_ack": {
              "type": "boolean",
              "description": "say 是否需要同伴回执（默认 true）：false=通知类播报，对方收到即被服务器记录送达、不必回「收到」，防乒乓"
            },
            "msg_type": {
              "type": "string",
              "enum": ["progress", "review", "question", "error"],
              "description": "say 消息类型（默认 progress）：progress=进度；review=审核结论；question=提问求助；error=错误报告——同伴按类过滤排错"
            },
            "severity": {
              "type": "string",
              "enum": ["normal", "warning", "error"],
              "description": "say 级别（默认 normal）：warning=警告；error=错误（注入带【错误】标记，同伴一眼定位谁出了问题）"
            },
            "ref": {
              "type": "string",
              "description": "ack 的引用目标：收到定向插话时原样回传插话里的 ref（如 inj-bravo-3）；普通 say 回执可省略"
            },
            "target": {
              "type": "string",
              "description": "review 的被审同伴代号（组内任一在场同伴代号）"
            },
            "verdict": {
              "type": "string",
              "enum": ["pass", "fail"],
              "description": "review 结论：pass=通过（放行 TA 交付）；fail=打回（必须附 text 原因）"
            },
            "token": { "type": "string", "description": "ack_ear 用：协议头「耳令牌」原样回传（per-lane 回执校验，勿修改）" },
            "peers": { "type": "array", "items": { "type": "string" }, "description": "（wakeup 自救重建用）同伴代号清单，不含自己——组档案被清档后带此参数+task 可按原组 id 重建组继续互唤" },
            "task": { "type": "string", "description": "（wakeup 自救重建用/create 建组必填）任务简述——重建组时登记任务目标，同伴 hear 恢复后知道继续干什么" },
            "chat_id": { "type": "string", "description": "（join/merge 用）指定对话窗 id；join 时绑定回场窗，缺省用当前窗" },
            "confirm": { "type": "boolean", "description": "（gc 用，默认 false）false=dry_run 只报告清单不动数据；true=确认真删并落盘（写操作）" },
            "mode": { "type": "string", "description": "（gc 用，默认 ghost）ghost=清幽灵空壳组；done=清已完结组（须带 team_ids）；lifecycle=清 TTL过期/假死组" },
            "team_ids": { "type": "array", "items": { "type": "string" }, "description": "（gc mode=done/lifecycle 用）显式点名的组 id 清单，防误删双保险" },
            "size": { "type": "integer", "description": "（create 用）建组人数，默认 3" },
            "n": { "type": "integer", "description": "（spawn 用）扩员人数，默认 1" },
            "codenames": { "type": "array", "items": { "type": "string" }, "description": "（spawn 用）指定新队友代号清单（北约音标池），缺省自动顺延" },
            "handoff": { "type": "string", "description": "（leave 用）交接一句话，广播全组后释放代号槽" },
            "note": { "type": "string", "description": "join 用：入组留言（≤120字，随入组通告全组广播，可空）" },
            "pin": { "type": "boolean", "description": "【v13.1 黑板钉区·note 专用】true=把这条便签钉上组黑板钉区（≤5条，全组 peek/feed 一眼可见；满了会拒绝并提示先挪钉）。只钉「当前最关键状态」：防撞车声明/谁在改哪个文件/组级结论，普通进度别钉" },
            "nid": { "type": "string", "description": "【v13.1 黑板钉区·unpin 专用】要挪掉的钉 id（p1/p2…，见 peek 返回 pins 列表）——黑板是全组的，任何人可挪过时钉" }
          },
          "required": ["action"]
        }
      }
    }
  },
  categories: {} // 分类统一在 tools-defs-categories.js 注册
});
