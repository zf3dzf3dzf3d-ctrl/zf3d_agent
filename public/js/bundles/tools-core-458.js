/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== tools-defs-core.js ==== */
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
        "description": "精确替换文件文本，自动备份 .bak。默认要求 old_text 仅匹配一处；多处替换必须显式传 all: true。支持单/多文件。",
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
            "all": {
              "type": "boolean",
              "description": "是否替换所有匹配（默认 false）。old_text 匹配多处时必须显式传 true，否则不会修改文件。"
            },
            "backup": {
              "type": "boolean",
              "description": "是否备份原文件为 .bak（默认 true）"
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

;

/* ==== tools-defs-agent.js ==== */
// ========== tools-defs-agent.js ==========
// 拆分自 tools-definitions.js，注册进 window.ToolDefinitions（见 tools-defs-registry.js）
window.registerToolDefs({
  tools: {
    "chat_context": {
      "type": "function",
      "function": {
        "name": "chat_context",
        "description": "直接读写数据库聊天记录（不触发AI回复）。read/insert/append/update/delete。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": [
                "read",
                "insert",
                "append",
                "update",
                "delete"
              ],
              "description": "操作类型：read=读取消息，insert/append=插入消息，update=修改消息，delete=删除消息"
            },
            "session_id": {
              "type": "string",
              "description": "单个窗口ID（与 session_ids 二选一）"
            },
            "session_ids": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "多个窗口ID数组（与 session_id 二选一）"
            },
            "limit": {
              "type": "integer",
              "description": "read操作时每个窗口读取的最近消息数，默认10"
            },
            "messages": {
              "type": "array",
              "description": "insert/append操作时插入的消息数组，每项为{role, content, model_id}（可选）"
            },
            "role": {
              "type": "string",
              "description": "insert/append单条消息时的角色（user/assistant/system）"
            },
            "content": {
              "type": "string",
              "description": "insert/append单条消息时的内容，或update操作时的新内容"
            },
            "message_id": {
              "type": "integer",
              "description": "update/delete操作时指定的消息ID"
            },
            "message_ids": {
              "type": "array",
              "items": {
                "type": "integer"
              },
              "description": "delete操作时批量删除的消息ID数组"
            },
            "model_id": {
              "type": "string",
              "description": "insert/append时指定模型ID（可选）"
            }
          },
          "required": [
            "action"
          ]
        }
      }
    },
    "chat_manage": {
      "type": "function",
      "function": {
        "name": "chat_manage",
        "description": "对话管理：create/close/move/send/list/arrange/pipeline/wait/review/review_wait/macro_save/macro_list/macro_run/macro_delete/register_tool/approve_tool/disable_tool/unregister_tool/list_tools/call_tool。【跨对话指挥链】wait=异步等待目标对话回复完成并空闲（chat_id必填，可选 idle_for_ms/require_reply/timeout_ms≤720000，返回Promise不冻结页面，拿到 last_reply_excerpt）；review=给目标对话派 count 个客观审核窗（chat_id必填，count默认2/上限5，gather默认true=自动回收重审；必须先 wait 让目标说完；返回已建 pair 数）；review_wait=轮询等审核出结论（chat_id必填，可选 batch_start=review返回的批次下界/timeout_ms/pass_score/excerpt_chars，返回 pairs+score_history+min_score+passed_all+need_rework+last_excerpt+autoloop_active，全 passed 才 success；返工/挂起等已出结论态会提前回报；若 need_rework>0 且 autoloop_active=true，说明自动重审闭环仍在跑（改完→复审→passed），须沿用同一 batch_start 再次 review_wait 取终局，勿直接关链）；close 时 chat_id 传 \"self\" 关闭发起方自己（须 last_step:true，且先落盘/异常态拒绝）。【误关防护】关闭他窗（非 self）且窗内有消息、或 close all，必须显式 confirm:true 才放行，否则被拒——优先 close self，不要动别人的窗。典型链：create B→send B→wait B→review B→review_wait B→close self。pipeline=画布流水线：传入 mermaid flowchart 文本（mermaid参数），自动在无限画布创建真实对话节点、按工程图布局连线，上游节点完成后自动汇流到下游，终点节点归总产出。可选 name=流水线名、model_id=节点模型、final_prompt=归总节点提示词、prompts={节点key:提示词} 定制各节点任务。宏系统：macro_save(name,steps,desc)=保存宏（steps=[{use:'chat_manage',args:{action:'create',...}},...]，步骤args中可用${参数名}占位）；macro_list=列出宏库；macro_run(name,params)=运行宏，params替换占位符，逐步串行执行、失败即中止并返回已完成步骤；macro_delete(name)=删除宏。自举工具库：register_tool(name,desc,params,code,dry_run?)=注册自定义 JS 工具（code 为函数体，可用变量 args/ctx；建议先 dry_run:true+test_args 沙箱试运行），状态 pending 需审核；approve_tool(name,approved:true)=审核通过启用；disable_tool=禁用；unregister_tool=删除回滚；list_tools=列出全部；call_tool(name,args)=调用已启用工具。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": [
                "create",
                "close",
                "move",
                "send",
                "list",
                "arrange",
                "pipeline",
                "wait",
                "review",
                "review_wait",
                "register_tool",
                "approve_tool",
                "disable_tool",
                "unregister_tool",
                "list_tools",
                "call_tool"
              ],
              "description": "操作类型：create=新建对话，close=关闭对话（chat_id='self'+last_step:true=关发起方自己），move=移动对话位置，send=向对话发送消息，list=列出所有对话，arrange=按状态排列所有对话为一排，pipeline=部署画布流水线（mermaid→真实对话节点编排），wait=异步等待目标对话空闲/回复完成（chat_id必填），review=给目标对话派 count 个审核窗（chat_id+count，错峰600ms建窗，gather默认true自动回收；返回 data.batch_start=本批次时间下界，请透传给 review_wait 以隔离历史审核）；review_wait=轮询取审核结论（chat_id，可选 batch_start/timeout_ms/pass_score/excerpt_chars，返回 pairs+score_history+min_score+passed_all+need_rework+autoloop_active+last_excerpt；全 passed 才 success，revising/modified/failed/suspended 属已出结论会提前回报不再空等；need_rework>0 且 autoloop_active=true 时返工非终局，须沿用同一 batch_start 再次 review_wait 等自动重审出终局 passed，勿直接关链），macro_save=保存宏(name+steps数组)，macro_list=列出宏库，macro_run=运行宏(name+params参数替换)，macro_delete=删除宏(name)，register_tool=注册自定义JS工具(name+desc+params+code，可dry_run:true沙箱试运行)，approve_tool=审核启用(name+approved:true)，disable_tool=禁用(name)，unregister_tool=删除回滚(name)，list_tools=列出全部，call_tool=调用已启用工具(name+args)"
            },
            "mermaid": {
              "type": "string",
              "description": "pipeline 操作：mermaid flowchart 文本，如 flowchart LR; A[需求]-->B[开发]; B-->C[归总]"
            },
            "final_prompt": {
              "type": "string",
              "description": "pipeline 操作：归总（终点）节点的提示词模板"
            },
            "prompts": {
              "type": "object",
              "description": "pipeline 操作可选：各节点定制提示词 {节点key: 提示词}"
            },
            "chat_id": {
              "type": "string",
              "description": "目标对话ID（如 cb1）。close/move/send/wait/review/review_wait 操作时需要。create 和 list 可省略。close 时传 \"all\" 关闭所有对话（高危，须 confirm:true）；close 时传 \"self\" 关闭发起命令的当前对话自己（须配合 last_step:true）；关闭他窗且窗内有消息也须 confirm:true"
            },
            "count": {
              "type": "integer",
              "minimum": 1,
              "maximum": 5,
              "description": "review 操作：派几个客观审核窗，默认 2，上限 5"
            },
            "gather": {
              "type": "boolean",
              "description": "review 操作：true（默认）=给这批审核配对挂自动回收凭证（审核通过即回收+重审目标），false=仅派单不自动回收"
            },
            "idle_for_ms": {
              "type": "integer",
              "minimum": 200,
              "description": "wait 操作：连续空闲判定毫秒数，默认 1200"
            },
            "timeout_ms": {
              "type": "integer",
              "minimum": 5000,
              "maximum": 720000,
              "description": "wait/review_wait 操作：等待上限毫秒，默认 300000（wait）/600000（review_wait），硬上限 720000（须低于工具层 15min 超时）"
            },
            "require_reply": {
              "type": "boolean",
              "description": "wait 操作：true=不仅空闲，还要求本轮新增了至少一条 assistant 回复才算完成（默认 false）"
            },
            "check_queue": {
              "type": "boolean",
              "description": "wait 操作：true（默认）=空闲判定同时检查队列非空则视为忙"
            },
            "pass_score": {
              "type": "integer",
              "description": "review_wait 操作：可选通过线覆盖，缺省跟随系统 window.ZF_PASS_LINE（默认 60）"
            },
            "excerpt_chars": {
              "type": "integer",
              "description": "wait/review_wait 操作：返回的末条回复摘要字符数，默认 200（review_wait 默认 300）"
            },
            "batch_start": {
              "type": "integer",
              "description": "review_wait 操作：可选。本批次派单的时间下界（毫秒时间戳），直接取 review 返回的 data.batch_start。传入后只统计该时刻之后新建的审核配对，排除目标对话上历史遗留的旧审核；不传则自动回落最近一次指挥链派单凭证（同对话才生效）"
            },
            "last_step": {
              "type": "boolean",
              "description": "close self 操作护栏：必须显式传 true 才允许关闭发起方自己，确认这是整条指挥链的最后一步且结论已交付完毕"
            },
            "message": {
              "type": "string",
              "description": "要发送的消息内容（send 操作时使用，create 操作时可附带初始消息自动发送）"
            },
            "model_id": {
              "type": "string",
              "description": "指定模型ID（create 操作可选，不传则用当前活跃对话的模型）"
            },
            "x": {
              "type": "integer",
              "description": "对话框左上角X坐标（move 操作时使用，create 操作可选指定位置）"
            },
            "y": {
              "type": "integer",
              "description": "对话框左上角Y坐标（move 操作时使用，create 操作可选指定位置）"
            },
            "auto_send": {
              "type": "boolean",
              "description": "create 操作时是否自动发送 message。新语义（20261116 bugfix）：传了 message 默认即自动发送（等效 true）；显式传 false 才只填入不发送"
            },
            "name": {
              "type": "string",
              "description": "宏名/自定义工具名（macro_save/macro_run/macro_delete/register_tool/approve_tool/disable_tool/unregister_tool/call_tool 操作时使用）"
            },
            "code": {
              "type": "string",
              "description": "register_tool：自定义工具的 JS 函数体源码（函数参数为 args、ctx，需 return 结果），≤128KB"
            },
            "desc": {
              "type": "string",
              "description": "register_tool/macro_save：工具/宏的功能描述"
            },
            "params": {
              "type": "object",
              "description": "macro_run：占位符参数替换表；register_tool：工具入参说明（JSON Schema 简化版）"
            },
            "steps": {
              "type": "array",
              "description": "macro_save：宏步骤数组 [{use:'chat_manage', args:{...}}]，args 中可用 ${参数名} 占位"
            },
            "args": {
              "type": "object",
              "description": "call_tool：传给自定义工具的入参对象"
            },
            "test_args": {
              "type": "object",
              "description": "register_tool + dry_run:true：沙箱试运行用的测试入参"
            },
            "dry_run": {
              "type": "boolean",
              "description": "register_tool：true 时仅本地沙箱试运行验证代码，不落盘"
            },
            "approved": {
              "type": "boolean",
              "description": "approve_tool：必须显式传 true 才会启用（审核闸门）"
            }
          },
          "required": [
            "action"
          ]
        }
      }
    },
    "chat_summary": {
      "type": "function",
      "function": {
        "name": "chat_summary",
        "description": "对话摘要管理。generate/save/read/list/delete。存储于 app_data 表。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": [
                "generate",
                "save",
                "read",
                "list",
                "delete"
              ],
              "description": "操作类型：generate=获取对话内容准备生成摘要，save=保存摘要，read=读取已保存摘要，list=列出所有摘要，delete=删除摘要"
            },
            "session_id": {
              "type": "string",
              "description": "单个窗口ID（与 session_ids 二选一）"
            },
            "session_ids": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "多个窗口ID数组（与 session_id 二选一）"
            },
            "summary": {
              "type": "string",
              "description": "save操作时单个摘要内容"
            },
            "summaries": {
              "type": "array",
              "description": "save操作时批量保存的摘要数组，每项为{session_id, summary, title}"
            },
            "title": {
              "type": "string",
              "description": "save操作时的对话标题"
            },
            "limit": {
              "type": "integer",
              "description": "generate操作时读取的消息上限，默认100"
            }
          },
          "required": [
            "action"
          ]
        }
      }
    },
    "search_chat": {
      "type": "function",
      "function": {
        "name": "search_chat",
        "description": "全局搜索对话内容。keyword/keywords 搜索，session_id 限定窗口。match_mode: any(OR)/all(AND)。",
        "parameters": {
          "type": "object",
          "properties": {
            "keyword": {
              "type": "string",
              "description": "单个搜索关键词（与 keywords 二选一）"
            },
            "keywords": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "多个搜索关键词数组，支持同时搜索多个词（与 keyword 二选一）"
            },
            "session_id": {
              "type": "string",
              "description": "指定单个窗口ID搜索（如 cb12）。不指定则搜索全部窗口（与 session_ids 二选一）"
            },
            "session_ids": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "指定多个窗口ID数组搜索（与 session_id 二选一）"
            },
            "match_mode": {
              "type": "string",
              "enum": [
                "any",
                "all"
              ],
              "description": "多关键词匹配模式：any=任一匹配即返回(OR,默认)，all=全部匹配才返回(AND)"
            },
            "limit": {
              "type": "integer",
              "description": "每个窗口最多返回的匹配数，默认50"
            },
            "role": {
              "type": "string",
              "description": "按角色过滤：user/assistant/tool/system。不传则不过滤"
            }
          },
          "required": []
        }
      }
    },
    "recent_questions": {
      "type": "function",
      "function": {
        "name": "recent_questions",
        "description": "查询近期用户问题。当对话中混入大量\"刷新\"\"继续\"等噪音消息导致遗忘原始问题时，用此工具快速定位用户真实意图。支持按关键字筛选（keyword）或正则表达式匹配（regex=true），指定单个窗口(session_id)或多个窗口(session_ids)。支持分页查询：limit控制每页条数（默认100），offset控制起始位置，可无限翻页查询全部历史记录。返回结果中含has_more和next_offset提示是否还有更多。",
        "parameters": {
          "type": "object",
          "properties": {
            "keyword": {
              "type": "string",
              "description": "关键字筛选。传入后只返回包含该关键字的问题，更快定位。regex=true时作为正则表达式"
            },
            "regex": {
              "type": "boolean",
              "description": "是否将keyword作为正则表达式匹配。默认false（普通文本包含匹配），true时启用正则"
            },
            "session_id": {
              "type": "string",
              "description": "指定单个窗口ID查询（如 cb1）。不指定则查询全部窗口（与 session_ids 二选一）"
            },
            "session_ids": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "指定多个窗口ID数组查询（与 session_id 二选一）"
            },
            "limit": {
              "type": "integer",
              "description": "每页返回条数，默认100。与offset配合使用实现分页，如limit=100&offset=0查第1-100条，limit=100&offset=100查第101-200条"
            },
            "offset": {
              "type": "integer",
              "description": "起始位置（跳过多少条），默认0。与limit配合实现无限分页查询"
            },
            "filter_noise": {
              "type": "boolean",
              "description": "是否过滤噪音消息（如\"刷新\"\"继续\"\"好的\"等），默认true"
            }
          },
          "required": []
        }
      }
    },
    "query_answers": {
      "type": "function",
      "function": {
        "name": "query_answers",
        "description": "根据用户问题关键字精准查询AI回复答案。与recent_questions对应：recent_questions查用户问题，本工具查对应的AI答案。通过关键字匹配用户问题后，自动找到紧随其后的assistant回复作为答案。支持正则表达式、分页、指定窗口。适用于精准回溯历史问答。",
        "parameters": {
          "type": "object",
          "properties": {
            "keyword": {
              "type": "string",
              "description": "必填。用户问题关键字，用于匹配历史问题。regex=true时作为正则表达式"
            },
            "regex": {
              "type": "boolean",
              "description": "是否将keyword作为正则表达式匹配。默认false（普通文本包含匹配），true时启用正则"
            },
            "session_id": {
              "type": "string",
              "description": "指定单个窗口ID查询（如 cb1）。不指定则查询全部窗口"
            },
            "session_ids": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "指定多个窗口ID数组查询"
            },
            "limit": {
              "type": "integer",
              "description": "每页返回条数，默认10，最大200。与offset配合使用实现分页"
            },
            "offset": {
              "type": "integer",
              "description": "起始位置（跳过多少条），默认0。与limit配合实现无限分页查询"
            },
            "answer_max_length": {
              "type": "integer",
              "description": "答案最大截取长度，默认2000字符"
            },
            "include_question": {
              "type": "boolean",
              "description": "是否在结果中包含原始问题内容，默认true"
            }
          },
          "required": [
            "keyword"
          ]
        }
      }
    },
    "long_term_memory": {
      "type": "function",
      "function": {
        "name": "long_term_memory",
        "description": "长期记忆管理（数据库持久化，跨对话复用，带 AGI 生命特征：越用越牢——get/search 命中自动提升强度与访问计数，常用记忆在 list/search 排序自动浮前，久不用的沉底但永不删除）。save=保存记忆，get=读取单条或多条，search=搜索记忆（0命中自动降级扫描项目记录返回疑似清单），list=列出全部，review=遗忘审查（只读分析：列低召回分/从未访问/疑似双写的清理候选+理由，永不自动删，删除必须显式 delete 由 AI/用户拍板），delete=删除单条或多条。每条记忆含 title/content/keywords/tags 及强度体征（strength/access_count/last_accessed_at）。适合存储用户偏好、项目经验、工具用法等需要跨对话保留的稳定信息；记忆库整体健康度用 memory_map 的 self_check 体检。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": [
                "save",
                "get",
                "search",
                "list",
                "review",
                "delete"
              ],
              "description": "操作类型：save=保存记忆，get=读取单条(需memory_id)或多条(需memory_ids)，search=关键词搜索，list=列出全部，review=遗忘审查(只读列清理候选+理由，永不自动删)，delete=删除单条(需memory_id)或多条(需memory_ids)"
            },
            "title": {
              "type": "string",
              "description": "记忆标题（save 时必填）"
            },
            "content": {
              "type": "string",
              "description": "记忆内容（save 时必填）"
            },
            "keywords": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "检索关键词（save 时可选；search 时与 keyword 二选一，支持多关键词搜索）"
            },
            "tags": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "分类标签（save 时可选）"
            },
            "memory_id": {
              "type": "string",
              "description": "记忆ID（get/delete 单条时用，与 memory_ids 二选一）"
            },
            "memory_ids": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "记忆ID数组（get/delete 批量操作时用，与 memory_id 二选一）"
            },
            "keyword": {
              "type": "string",
              "description": "搜索关键词（search 时必填，与 keywords 二选一）"
            },
            "match_mode": {
              "type": "string",
              "enum": [
                "any",
                "all"
              ],
              "description": "多关键词匹配模式：any=任一匹配(OR,默认)，all=全部匹配(AND)。需配合 keywords 使用"
            },
            "limit": {
              "type": "integer",
              "description": "返回数量上限（search/list 时可选，默认20）"
            }
          },
          "required": [
            "action"
          ]
        }
      }
    },
    "memory_map": {
      "type": "function",
      "function": {
        "name": "memory_map",
        "description": "记忆系统导航图（元认知入口）。省略参数=列出全部7套记忆机制（table_memory/long_term_memory/project_record/工作日志/git快照/main_brain/浏览器profile）各自用途与写入决策规则，写记忆前先看一眼防写错地方；action=self_check=记忆库元认知体检（各库容量/末次写入/习惯病告警，纯只读）；detail=按名查单套详情。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": [
                "self_check"
              ],
              "description": "可选操作：self_check=记忆库体检（长期记忆条数/项目记录数/7天活跃度/失衡告警）；省略时返回7套记忆导航总览"
            },
            "detail": {
              "type": "string",
              "description": "可选。按名称模糊查单套记忆详情（如 detail=long_term_memory 或 detail=浏览器）"
            }
          }
        }
      }
    },
    "ram_cache": {
      "type": "function",
      "function": {
        "name": "ram_cache",
        "description": "内存缓存管理（纯内存，不落盘，读写极快）。set=写入键值对，get=读取值，delete=删除键，clear=清空全部，list=列出所有键，has=检查键是否存在。适合编程时临时缓存中间结果、传递数据、记录状态。重启后清空。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": [
                "set",
                "get",
                "delete",
                "clear",
                "list",
                "has"
              ],
              "description": "操作类型：set=写入，get=读取单个或多个，delete=删除单个或多个键，clear=清空全部，list=列出所有键，has=检查单个或多个键是否存在"
            },
            "key": {
              "type": "string",
              "description": "缓存键名（set/get/delete/has 单个操作时用，与 keys 二选一）"
            },
            "keys": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "缓存键名数组（get/delete/has 批量操作时用，与 key 二选一）"
            },
            "value": {
              "type": "string",
              "description": "缓存值（set 时必填）"
            },
            "ttl": {
              "type": "integer",
              "description": "存活秒数，超时自动失效（set 时可选，0=永久）"
            }
          },
          "required": [
            "action"
          ]
        }
      }
    },
    "schedule": {
      "type": "function",
      "function": {
        "name": "schedule",
        "description": "定时循环执行 shell 命令。支持条件停止(stop_on_success/stop_on_output)。后台运行不阻塞。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": [
                "start",
                "stop",
                "list",
                "status"
              ],
              "description": "操作类型：start=启动定时任务，stop=停止任务，list=列出所有运行中的任务，status=查看单个任务状态"
            },
            "name": {
              "type": "string",
              "description": "任务名称（唯一标识），start/stop/status 时必填"
            },
            "code": {
              "type": "string",
              "description": "要执行的 shell 命令（start 时必填）。例如 \"echo hello\" 或 \"python backup.py\""
            },
            "interval": {
              "type": "number",
              "description": "执行间隔（秒）。默认 60 秒，最小 0.5 秒，最大 86400 秒（24小时）"
            },
            "max_times": {
              "type": "integer",
              "description": "最大执行次数。0=无限循环（默认），>0 则执行指定次数后自动停止"
            },
            "stop_on_success": {
              "type": "boolean",
              "description": "条件停止：当命令退出码为 0（成功）时自动停止任务。适用于轮询等待、重试到成功等场景。默认 false"
            },
            "stop_on_output": {
              "type": "string",
              "description": "条件停止：当命令输出中包含此字符串时自动停止任务。例如设为 \"ok\" 则输出含 ok 时停止。默认空（不检查）"
            },
            "auto_start": {
              "type": "boolean",
              "description": "重启自愈：true=服务器重启后自动续跑此任务（保活类任务必开）；手动 stop 会清除该标记（用户意图优先）。默认 false"
            }
          },
          "required": [
            "action"
          ]
        }
      }
    },
    "wait": {
      "type": "function",
      "function": {
        "name": "wait",
        "description": "等待指定秒数后继续。用于延迟、轮询等。",
        "parameters": {
          "type": "object",
          "properties": {
            "seconds": {
              "type": "number",
              "description": "要等待的秒数（支持小数，如 0.5 表示半秒）。默认 1 秒，最大 300 秒（5分钟）。"
            }
          },
          "required": [
            "seconds"
          ]
        }
      }
    },
    "monitor": {
      "type": "function",
      "function": {
        "name": "monitor",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": [
                "send",
                "status",
                "list",
                "merge"
              ],
              "description": "操作类型：send=向目标窗口队列发送消息（前端自动拾取触发AI），status=查询窗口最近消息，list=列出所有窗口概况，merge=合并指定窗口的排队消息+上下文到新窗口（自动清空队列）"
            },
            "chat_id": {
              "type": "string",
              "description": "send操作时目标窗口ID（如 cb1、cb2）"
            },
            "message": {
              "type": "string",
              "description": "send操作时要发送给AI的消息内容"
            },
            "session_id": {
              "type": "string",
              "description": "status操作时单个窗口ID"
            },
            "session_ids": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "status操作时多个窗口ID数组"
            },
            "limit": {
              "type": "integer",
              "description": "status操作时每个窗口返回的最近消息数，默认5"
            }
          },
          "required": [
            "action"
          ]
        }
      }
    },
    "net": {
      "type": "function",
      "function": {
        "name": "net",
        "description": "抓取网页返回文本。url 单个，urls 数组多个。自动去 HTML 标签。",
        "parameters": {
          "type": "object",
          "properties": {
            "url": {
              "type": "string",
              "description": "网页 URL（与 urls 二选一）"
            },
            "urls": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "多 URL 数组（与 url 二选一）"
            },
            "raw_html": {
              "type": "boolean",
              "description": "true 返回原始 HTML，默认 false 返回纯文本"
            },
            "max_chars": {
              "type": "integer",
              "description": "内容字符上限，默认 6000"
            }
          },
          "required": []
        }
      }
    },
    "web_read": {
      "type": "function",
      "function": {
        "name": "web_read",
        "description": "智能提取网页正文（优于 net 的首选读页工具）：自动剔除广告/导航/噪声，块级密度打分选主块，返回 {title,text,links,stats}。用于：读搜索结果的原文、网页内容消化。裸域名自动补 https://。",
        "parameters": {
          "type": "object",
          "properties": {
            "url": {
              "type": "string",
              "description": "要读取的网页 URL（必填）"
            },
            "max_len": {
              "type": "integer",
              "description": "返回正文字符上限，500~50000，默认 20000"
            },
            "links_limit": {
              "type": "integer",
              "description": "链接清单最多条数，0~200，默认 60"
            },
            "include_links": {
              "type": "boolean",
              "description": "是否附带链接清单，默认 true"
            },
            "http_downgrade": {
              "type": "boolean",
              "description": "允许降级 http（默认 https 优先；仅站点无 https 时开启）"
            }
          },
          "required": ["url"]
        }
      }
    },
    "web_search": {
      "type": "function",
      "function": {
        "name": "web_search",
        "description": "网页搜索，返回结构化结果 [{title,url,snippet}]，无需 API Key。用于：实时信息（新闻/价格/最新发布）、文档最新版本、知识截止后的任何内容。搜到后配 web_read 读原文取深度内容。",
        "parameters": {
          "type": "object",
          "properties": {
            "query": {
              "type": "string",
              "description": "搜索关键词（必填）"
            },
            "engine": {
              "type": "string",
              "enum": ["auto", "bing", "baidu"],
              "description": "搜索引擎：auto=Bing HTML→Bing RSS→百度 自动降级链（默认）、bing、baidu"
            },
            "max_results": {
              "type": "integer",
              "description": "结果条数 1~20，默认 8"
            },
            "timeout": {
              "type": "integer",
              "description": "超时秒数，默认 15"
            }
          },
          "required": ["query"]
        }
      }
    },
    "work_order": {
      "type": "function",
      "function": {
        "name": "work_order",
        "description": "工单清单工具。多轮规划：先创建工单、逐步添加任务项（读文件/写文件/运行命令/搜索等），可多轮修改，准备好后一次性查看全部任务并批量执行。支持按会话隔离，不同对话各自独立。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": [
                "create",
                "add",
                "update",
                "remove",
                "show",
                "clear"
              ],
              "description": "操作类型：create=创建工单（需title），add=添加任务项，update=修改任务项（需item_id），remove=删除任务项（需item_id），show=查看当前工单，clear=清空工单"
            },
            "title": {
              "type": "string",
              "description": "工单标题（create 时必填）"
            },
            "item_type": {
              "type": "string",
              "enum": [
                "read",
                "write",
                "run",
                "search",
                "custom"
              ],
              "description": "任务项类型：read=读文件，write=写文件，run=运行命令，search=搜索，custom=自定义"
            },
            "target": {
              "type": "string",
              "description": "任务目标（文件路径/命令/搜索词等）"
            },
            "action_desc": {
              "type": "string",
              "description": "对该任务项的具体操作描述"
            },
            "params": {
              "type": "string",
              "description": "额外参数（如写入内容、搜索路径等）"
            },
            "note": {
              "type": "string",
              "description": "备注说明"
            },
            "item_id": {
              "type": "integer",
              "description": "任务项ID（update/remove 时必填）"
            },
            "new_note": {
              "type": "string",
              "description": "更新后的备注（update 时可选）"
            },
            "new_status": {
              "type": "string",
              "enum": [
                "pending",
                "done",
                "skipped"
              ],
              "description": "更新任务状态（update 时可选）"
            }
          },
          "required": [
            "action"
          ]
        }
      }
    }
  },
  categories: {} // 分类统一在 tools-defs-categories.js 注册
});

;

/* ==== tools-defs-dev.js ==== */
// ========== tools-defs-dev.js ==========
// 拆分自 tools-definitions.js，注册进 window.ToolDefinitions（见 tools-defs-registry.js）
window.registerToolDefs({
  tools: {
    "timeline": {
      "type": "function",
      "function": {
        "name": "timeline",
        "description": "时间线浏览器（多维回溯）：列出账本步骤/快照/git提交三合一时间线；detail 查看某步骤详情；rollback 安全回滚（按 step 委托 undo_step 安全回退，按 commit 用 revert，绝不硬重置删历史）。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "description": "list=列出时间线（默认），detail=查看某账本步骤详情，rollback=回滚"
            },
            "step": {
              "type": "integer",
              "description": "账本步骤号（detail/rollback 用）"
            },
            "commit": {
              "type": "string",
              "description": "git 提交哈希（rollback 用，revert 该提交）"
            },
            "limit": {
              "type": "integer",
              "description": "list 返回条数，默认 50"
            },
            "path": {
              "type": "string",
              "description": "项目路径（默认项目根目录）"
            }
          },
          "required": []
        }
      }
    },
    "doc_read": {
      "type": "function",
      "function": {
        "name": "doc_read",
        "description": "统一文档读取（2026-12-05 文档攻坚新增，v6.2.1 演进）：PDF/Word(docx)/PPT(pptx)/Excel(xlsx)/CSV/TXT/MD/JSON/HTML → 模型友好文本。PDF 支持 pages 分页（如 '1-5,8'）；docx 支持 mode=outline 只取标题大纲；pptx 支持 mode=markdown 输出 Markdown（页标题#/表格 MD 表/演讲备注）；全格式支持 offset/limit 流式分块（长文档防上下文爆炸，续读用返回 meta.next_offset）；xlsx 支持 sheet/max_rows/max_cells；超 16000 字自动截断并提示分批读。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "文档路径（项目内相对路径或绝对路径）"
            },
            "pages": {
              "type": "string",
              "description": "PDF 页范围，如 '1-5,8'（省略=全部页）"
            },
            "sheet": {
              "type": "string",
              "description": "Excel 工作表名（省略=第一个表）"
            },
            "mode": {
              "type": "string",
              "description": "docx 模式：full=全文（默认），outline=只取标题大纲"
            },
            "max_rows": {
              "type": "integer",
              "description": "Excel/CSV 最大读取行数，默认 200"
            },
            "max_chars": {
              "type": "integer",
              "description": "返回文本字符上限，默认 16000，超长自动截断"
            },
            "mode": {
              "type": "string",
              "description": "读取模式：full=全文（默认）、outline=docx 仅标题大纲、markdown=pptx 转 Markdown（页标题#/MD表格/备注）"
            },
            "offset": {
              "type": "integer",
              "description": "流式分块起始偏移（字符数，默认 0），配合 limit 长文档分块续读"
            },
            "limit": {
              "type": "integer",
              "description": "流式分块本次取多少字符（省略=读到 max_chars 截断），续读位置见返回 meta.next_offset"
            }
          },
          "required": ["path"]
        }
      }
    },
    "doc_make": {
      "type": "function",
      "function": {
        "name": "doc_make",
        "description": "AI 文档生成四格式（2026-12-05 文档攻坚，v6.2.1 扩展）：fmt=docx 用 content 块数组（h1/h2/h3/p/bold/list/numlist/table/code/pagebreak）；fmt=xlsx 用 sheets=[{name,rows}] 首行自动加粗冻结；fmt=pptx 用 title+slides=[{title,bullets}]（python-pptx，封面+bullet 页）；fmt=pdf 用 title+content（pymupdf china-s 中文字体，自动换页换行，仅纯文本排版）。PPT 也可用 ppt_gen 工具。目标已存在默认加时间戳后缀不覆盖（overwrite=true 才覆盖）。返回绝对路径，可用 doc_read 读回校验。",
        "parameters": {
          "type": "object",
          "properties": {
            "fmt": {
              "type": "string",
              "description": "输出格式：docx 或 xlsx"
            },
            "path": {
              "type": "string",
              "description": "输出路径（相对项目根，子目录自动创建）"
            },
            "title": {
              "type": "string",
              "description": "docx 文档主标题（可选）"
            },
            "content": {
              "type": "array",
              "description": "docx 内容块数组，如 [{\"h1\":\"第一章\"},{\"p\":\"正文\"},{\"list\":[\"要点\"]},{\"table\":[[\"列A\",\"列B\"],[\"1\",\"2\"]]},{\"code\":\"print(1)\"}]"
            },
            "sheets": {
              "type": "array",
              "description": "xlsx 工作表数组：[{\"name\":\"Sheet1\",\"rows\":[[\"列A\",\"列B\"],[1,2]]}]"
            },
            "overwrite": {
              "type": "boolean",
              "description": "目标已存在时是否覆盖（默认 false=自动加时间戳后缀）"
            }
          },
          "required": ["fmt", "path"]
        }
      }
    },
    "git_save": {
      "type": "function",
      "function": {
        "name": "git_save",
        "description": "Git 保存（git add -A + commit）。可选 push。返回结果和最近 commit。空 message 时自动做 CC 语义推断生成规范消息。",
        "parameters": {
          "type": "object",
          "properties": {
            "message": {
              "type": "string",
              "description": "提交信息（commit message）。省略时自动生成 \"auto: git save @ 时间\""
            },
            "path": {
              "type": "string",
              "description": "Git 仓库路径，默认为项目根目录"
            },
            "push": {
              "type": "boolean",
              "description": "是否在 commit 后执行 git push，默认 false"
            },
            "sign": {
              "type": "boolean",
              "description": "GPG 签名提交（git commit -S）。需本机 gpg 已配置签名钥，未配置时提交会失败并返回 gpg 错误详情"
            },
            "gitmoji": {
              "type": "boolean",
              "description": "语义推断消息加 GitMoji emoji 前缀（✨ feat: ...，gitmoji.dev 规范），默认 false"
            },
            "files": {
              "type": "array",
              "description": "精确暂存：文件路径数组（相对仓库根）。提供时只 add 这些文件（推荐，防止误提交临时文件）；省略时保持 git add -A 全量暂存"
            },
            "dry_run": {
              "type": "boolean",
              "description": "只读观察模式：true 时只跑 status/diff --stat/log -3 四条只读命令，不 add 不 commit 不 push。保存前先 dry_run 看一眼再决定精确暂存哪些文件（符合 git 不自动保存原则）"
            },
            "skip_secret_check": {
              "type": "boolean",
              "description": "跳过提交前密钥扫描闸门（仅误报时用，默认 false；使用会留痕在 steps）"
            }
          },
          "required": []
        }
      }
    },
    "git_status": {
      "type": "function",
      "function": {
        "name": "git_status",
        "description": "查看工作区状态：当前分支/领先落后/最近提交，变更文件按 staged/unstaged/untracked/conflicted 分组。提交前先看状态。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": { "type": "string", "description": "Git 仓库路径，默认项目根目录" }
          },
          "required": []
        }
      }
    },
    "git_branch": {
      "type": "function",
      "function": {
        "name": "git_branch",
        "description": "Git 分支管理：list=列出全部分支（含当前标记与最后提交）；create=新建分支（不切换）；switch=切换分支（工作区有未提交改动时拒绝，防丢失）；delete=删除分支（仅已合并的安全删除 -d）；release=语义化版本号推导（读 tag 基线+其后提交，feat→MINOR/fix→PATCH/breaking→MAJOR，输出 next 版本与 CHANGELOG 分段，纯只读不打 tag）。",
        "parameters": {
          "type": "object",
          "properties": {
            "op": { "type": "string", "enum": ["list", "create", "switch", "delete", "release"], "description": "操作类型，默认 list" },
            "name": { "type": "string", "description": "分支名（create/switch/delete 必填）" },
            "count": { "type": "integer", "description": "release 用：扫描提交窗口上限，默认 500（10~2000）" },
            "path": { "type": "string", "description": "Git 仓库路径，默认项目根目录" }
          },
          "required": []
        }
      }
    },
    "git_release": {
      "type": "function",
      "function": {
        "name": "git_release",
        "description": "semantic-release 式发布（执行版）：从最新 vX.Y.Z tag 起收集提交，feat→MINOR/fix|perf→PATCH/BREAKING CHANGE→MAJOR 推导下一版本，生成 CHANGELOG Markdown；body.tag=true 时打 annotated tag（幂等保护，已存在则跳过）。只读预览请用 git_branch op=release；本工具可落 tag 完成发布闭环。快照提交不参与推导。",
        "parameters": {
          "type": "object",
          "properties": {
            "current": { "type": "string", "description": "显式当前版本（如 v1.2.3），缺省自动探测最新 vX.Y.Z tag，再缺省 v0.0.0" },
            "tag": { "type": "boolean", "description": "true=推导成功后打 annotated tag（幂等：已存在跳过）" },
            "limit": { "type": "integer", "description": "扫描提交窗口上限，默认 400（10~2000）" },
            "path": { "type": "string", "description": "Git 仓库路径，默认项目根目录" }
          },
          "required": []
        }
      }
    },
    "git_blame": {
      "type": "function",
      "function": {
        "name": "git_blame",
        "description": "逐行追溯（git blame）：查看某文件每一行是谁在哪次提交改的，支持行范围。排查「这段代码谁写的/哪次改的」必备。",
        "parameters": {
          "type": "object",
          "properties": {
            "file": { "type": "string", "description": "文件相对路径（必填）" },
            "start": { "type": "integer", "description": "起始行号（1 基，可选）" },
            "end": { "type": "integer", "description": "结束行号（可选）" },
            "path": { "type": "string", "description": "Git 仓库路径，默认项目根目录" }
          },
          "required": ["file"]
        }
      }
    },
    "git_search": {
      "type": "function",
      "function": {
        "name": "git_search",
        "description": "提交历史搜索：mode=message 按提交说明正则搜索（默认，忽略大小写）；mode=code 搜增删过该代码片段的提交（git log -S pickaxe）。可限定 file 只搜某文件。",
        "parameters": {
          "type": "object",
          "properties": {
            "query": { "type": "string", "description": "搜索关键词（必填）" },
            "mode": { "type": "string", "enum": ["message", "code"], "description": "message=搜提交说明（默认）；code=搜代码增删（pickaxe）" },
            "file": { "type": "string", "description": "限定文件路径（可选）" },
            "count": { "type": "integer", "description": "返回条数上限，默认 50，最大 200" },
            "path": { "type": "string", "description": "Git 仓库路径，默认项目根目录" }
          },
          "required": ["query"]
        }
      }
    },
    "git_secret_scan": {
      "type": "function",
      "function": {
        "name": "git_secret_scan",
        "description": "提交前敏感信息扫描（对标 GitHub push protection）：对已暂存改动扫描 AWS/GitHub/OpenAI/私钥块等密钥模式，finding 带 file 逐文件归因定位。git_save 已内嵌闸门自动拦截 critical；本工具用于查看详细命中位置。",
        "parameters": {
          "type": "object",
          "properties": {
            "mode": { "type": "string", "enum": ["scan", "status"], "description": "scan=返回全部命中详情（默认，含 file 归因）；status=仅摘要计数" },
            "path": { "type": "string", "description": "Git 仓库路径，默认项目根目录" }
          },
          "required": []
        }
      }
    },
    "timeline": {
      "type": "function",
      "function": {
        "name": "timeline",
        "description": "时间线浏览器（多维回溯入口）：聚合变更账本/快照/Git 提交为一条时间线；可查看某步骤详情，或按 step/commit 一键回滚（安全回退，绝不硬重置）。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": ["list", "detail", "rollback"],
              "description": "list=列出时间线(默认)；detail=查看某步骤详情；rollback=回滚"
            },
            "limit": {
              "type": "integer",
              "description": "list 模式返回条数，默认 50"
            },
            "step": {
              "type": "integer",
              "description": "detail/rollback：账本步骤号"
            },
            "commit": {
              "type": "string",
              "description": "rollback：Git 提交哈希（与 step 二选一）"
            },
            "path": {
              "type": "string",
              "description": "项目路径，默认项目根目录"
            }
          },
          "required": []
        }
      }
    },
    "git_log": {
      "type": "function",
      "function": {
        "name": "git_log",
        "description": "查看 Git 提交历史(git log)。支持限制数量、按作者过滤。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "Git 仓库路径（默认项目根目录）"
            },
            "count": {
              "type": "integer",
              "description": "返回最近多少条提交记录（默认 20）"
            },
            "author": {
              "type": "string",
              "description": "按作者过滤（可选，如 \"张三\"）"
            },
            "oneline": {
              "type": "boolean",
              "description": "true=简洁模式每行一条(默认)，false=完整信息含作者日期"
            },
            "file": {
              "type": "string",
              "description": "（单个）查看指定文件的提交历史（可选）"
            },
            "files": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "（多个）查看多个文件的提交历史（与 file 二选一）"
            }
          },
          "required": []
        }
      }
    },
    "code_outline": {
      "type": "function",
      "function": {
        "name": "code_outline",
        "description": "分析代码结构，提取函数/类/方法骨架信息。支持 .py/.js/.java 等。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "代码文件路径"
            },
            "paths": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "多个代码文件路径数组（批量分析）"
            }
          },
          "required": [
            "path"
          ]
        }
      }
    },
    "diff_preview": {
      "type": "function",
      "function": {
        "name": "diff_preview",
        "description": "查看 Git 差异(git diff)。staged/unstaged 可选，可指定文件。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "Git 仓库路径（默认项目根目录）"
            },
            "staged": {
              "type": "boolean",
              "description": "true=查看暂存区差异(git diff --cached)，false=查看工作区差异(git diff)，默认 false"
            },
            "file": {
              "type": "string",
              "description": "（单个）指定文件路径过滤差异（可选，如 src/app.js）"
            },
            "files": {
              "type": "array",
              "items": {
                "type": "string"
              },
              "description": "（多个）指定文件路径数组过滤差异（与 file 二选一）"
            },
            "max_lines": {
              "type": "integer",
              "description": "最大返回行数（默认 200，防止输出过长）"
            }
          },
          "required": []
        }
      }
    },
    "list_dir": {
      "type": "function",
      "function": {
        "name": "list_dir",
        "description": "列出目录内容，支持排序和显示文件大小/时间。",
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
            "show_hidden": {
              "type": "boolean",
              "description": "是否显示隐藏文件（以 . 开头的文件，默认 false）"
            },
            "sort_by": {
              "type": "string",
              "enum": [
                "name",
                "size",
                "modified"
              ],
              "description": "排序方式（默认 name，可选 size 或 modified）"
            }
          },
          "required": []
        }
      }
    },
    "regex_search": {
      "type": "function",
      "function": {
        "name": "regex_search",
        "description": "正则表达式搜索工具（始终正则模式）。支持文件/文件夹、单路径/多路径。输出匹配行、捕获组、上下文。比 search_in_files+regex=true 更强大：自动提取捕获组、高亮匹配位置。",
        "parameters": {
          "type": "object",
          "properties": {
            "pattern": {
              "type": "string",
              "description": "正则表达式（必填）。如 \\bdef\\s+(\\w+) 匹配Python函数定义"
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
            "case_insensitive": {
              "type": "boolean",
              "description": "是否不区分大小写（默认 false）"
            },
            "max_results": {
              "type": "integer",
              "description": "最大返回匹配数（默认 50）"
            },
            "context_lines": {
              "type": "integer",
              "description": "每个匹配显示几行上下文（默认 2）"
            },
            "file_type": {
              "type": "string",
              "description": "按扩展名过滤搜索文件，如 .py 或 .js"
            },
            "show_groups": {
              "type": "boolean",
              "description": "是否显示捕获组详情（默认 true）"
            }
          },
          "required": [
            "pattern"
          ]
        }
      }
    },
    "code_search": {
      "type": "function",
      "function": {
        "name": "code_search",
        "description": "智能代码检索（词法+符号混合，对标 ripgrep/Claude Code agentic grep）：线程池并行扫描+mtime指纹缓存（热查询毫秒级）；四种模式 mode=content 内容检索（结果按相关度score降序）/definition 精确定位定义行（def/class/function/import）/reference 找引用（自动排除定义行）/symbol 符号表聚合（按符号归组）/map 全仓结构地图（Aider repo map 精髓：ast 抽符号+跨文件引用图排序+预算裁剪，query 可空）。支持正则、大小写开关、扩展名过滤、上下文行、跳过垃圾目录。比 search_in_files 强在：缓存加速、找定义/引用一次到位、相关度排序、符号级导航。",
        "parameters": {
          "type": "object",
          "properties": {
            "query": {
              "type": "string",
              "description": "检索关键词或正则（必填）"
            },
            "path": {
              "type": "string",
              "description": "（单个）文件或目录路径，默认当前工作目录"
            },
            "paths": {
              "type": "array",
              "items": { "type": "string" },
              "description": "（多个）文件或目录路径数组，与 path 二选一"
            },
            "mode": {
              "type": "string",
              "enum": ["content", "definition", "reference", "symbol", "map"],
              "description": "content=内容检索(默认,带score排序)；definition=只找定义行(def/class/function)；reference=只找引用(排除定义行)；symbol=符号表聚合视图"
            },
            "regex": {
              "type": "boolean",
              "description": "query 是否按正则解释（默认 false 关键词字面匹配）"
            },
            "case_insensitive": {
              "type": "boolean",
              "description": "是否不区分大小写（默认 false）"
            },
            "file_type": {
              "type": "string",
              "description": "按扩展名过滤，如 .py 或 .js"
            },
            "context_lines": {
              "type": "integer",
              "description": "每个匹配显示几行上下文（默认 0，definition/reference 模式自动 1）"
            },
            "max_results": {
              "type": "integer",
              "description": "最大返回匹配数（默认 60）"
            },
            "use_cache": {
              "type": "boolean",
              "description": "是否使用 mtime 指纹缓存加速（默认 true；false=强制全量重扫）"
            }
          },
          "required": ["query"]
        }
      }
    },
    "timeline": {
      "type": "function",
      "function": {
        "name": "timeline",
        "description": "时间线浏览器（多维回溯入口）：聚合账本步骤(steps.jsonl)、快照(snapshot_*.zip)、git提交为一条时间线。action=list 列出变更与回滚点；action=detail 查看某步骤详情；action=rollback 一键回滚（step→undo_step安全回退 / commit→revert，绝不硬重置）。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": ["list", "detail", "rollback"],
              "description": "list=时间线列表(默认)；detail=查看某步骤；rollback=回滚"
            },
            "step": {
              "type": "integer",
              "description": "账本步骤号（detail/rollback 用）"
            },
            "commit": {
              "type": "string",
              "description": "提交哈希（rollback 用，revert该提交）"
            },
            "limit": {
              "type": "integer",
              "description": "list 返回条数，默认 50"
            },
            "path": {
              "type": "string",
              "description": "项目路径，默认当前项目"
            }
          },
          "required": []
        }
      }
    },
    "switch_port": {
      "type": "function",
      "function": {
        "name": "switch_port",
        "description": "切换本地智能体服务端口。直接传入目标端口即可；工具会校验端口、更新 private/port.txt，并可选启动新服务。适用于用户要求切换访问端口。",
        "parameters": {
          "type": "object",
          "properties": {
            "port": {
              "type": "integer",
              "description": "目标端口，1024-65535。仅查询状态时可省略。"
            },
            "start": {
              "type": "boolean",
              "description": "是否在写入后启动新端口服务，默认 true。"
            },
            "open_browser": {
              "type": "boolean",
              "description": "切换成功后是否打开浏览器，默认 false。"
            },
            "status": {
              "type": "boolean",
              "description": "仅查询当前端口状态，不进行切换。"
            }
          },
          "required": []
        }
      }
    },
    "table_memory": {
      "type": "function",
      "function": {
        "name": "table_memory",
        "description": "通用表格记忆（SQLite 持久化，跨对话复用，领域无关）。表名和字段由你按需创建/填写：create_table=建表，insert=插一条记录，query=查询（可按字段过滤），get/update/delete=按 id 操作，stats=对数值字段自动统计（均值/最大/最小/趋势），list_tables=列出所有表。适合每日打卡、运营数据记录（如发帖热度/点赞/流量）、长期观察统计等需要跨对话持久化的表格数据。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": ["create_table", "list_tables", "drop_table", "insert", "query", "get", "update", "delete", "stats", "batch"],
              "description": "操作类型：create_table=建表，list_tables=列所有表，drop_table=删表，insert=插入记录，query=查询，get=按id取一条，update=按id修改，delete=按id删除，stats=数值字段统计，batch=一次批量执行多个操作（多条插入/更新推荐用 batch，一次调用更快）"
            },
            "table": {
              "type": "string",
              "description": "表名，如：游泳打卡、游戏战绩、发帖运营。除 list_tables 外必填"
            },
            "data": {
              "type": "string",
              "description": "insert/update 时的记录内容，JSON 对象字符串，字段名任意（中文亦可），如：{\"日期\":\"2026-09-03\",\"点赞\":120,\"阅读\":3000}"
            },
            "id": {
              "type": "integer",
              "description": "记录 id（get/update/delete 时必填）"
            },
            "where": {
              "type": "string",
              "description": "query 时的过滤条件，JSON 对象字符串（等值匹配），如：{\"日期\":\"2026-09-03\"}"
            },
            "order": {
              "type": "string",
              "description": "query 时排序字段，前加 - 表示倒序，如：-created_at"
            },
            "limit": {
              "type": "integer",
              "description": "query 返回条数上限"
            },
            "field": {
              "type": "string",
              "description": "stats 时要统计的数值字段名"
            },
            "operations": {
              "type": "string",
              "description": "batch 时的操作数组 JSON 字符串，每项是完整单次操作（含 action 及参数），如：[{\"action\":\"create_table\",\"table\":\"发帖运营\"},{\"action\":\"insert\",\"table\":\"发帖运营\",\"data\":\"{\\\"日期\\\":\\\"2026-09-03\\\",\\\"点赞\\\":120}\"},{\"action\":\"query\",\"table\":\"发帖运营\",\"limit\":10}]"
            }
          },
          "required": ["action"]
        }
      }
    },
    "undo_changes": {
      "type": "function",
      "function": {
        "name": "undo_changes",
        "description": "撤销本步任务的所有文件改动（安全网）：依据前端账本记录，把写入的文件用 .bak 备份还原、删除新建文件、对调移动。接收 changes 数组（每项含 path、backup_path、op=write/move，move 另需 src/dst）。",
        "parameters": {
          "type": "object",
          "properties": {
            "changes": {
              "type": "string",
              "description": "撤销清单 JSON 数组字符串，每项：{\"path\":\"文件路径\",\"backup_path\":\".bak路径（新建文件省略）\",\"op\":\"write 或 move\",\"src\":\"原路径（move 用）\",\"dst\":\"新路径（move 用）\"}"
            }
          },
          "required": ["changes"]
        }
      }
    },
    "undo_step": {
      "type": "function",
      "function": {
        "name": "undo_step",
        "description": "撤销本步（git 安全回退）：根据 private/agent_steps/steps.jsonl 找到最后一个未撤销步骤并安全回退——工作区脏先 stash 保护；目标是 HEAD 则 reset --hard；后续已有新提交则 revert 反向提交，绝不硬重置抹掉历史。scope=ai 时 Aider 式 /undo：只回滚 [自动快照]/[AI] 前缀的机器提交，跳过人类手工提交（账本缺 message 时以 git log 提交主题实证）。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "项目路径（默认项目根目录）"
            },
            "step": {
              "type": "integer",
              "description": "要撤销的步骤号（默认最近一个未撤销步骤）"
            },
            "scope": {
              "type": "string",
              "description": "传 ai 时 Aider 式 /undo：只回滚 [自动快照]/[AI] 前缀机器提交，自动跳过人类手工提交"
            }
          },
          "required": []
        }
      }
    },
    "self_check": {
      "type": "function",
      "function": {
        "name": "self_check",
        "description": "AI 轻量自验收（git 双快照对比）：action=start 在任务开始打起点快照，action=finish 在收尾打终点快照并对比，输出逐文件 +/- 行数明细，暴露『声称改了却没落盘』。注册表支持多会话并发。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": ["start", "finish"],
              "description": "start=打起点快照，finish=打终点快照并对比返回差距摘要"
            },
            "chatId": {
              "type": "string",
              "description": "会话 ID（用于多会话并发隔离）"
            },
            "path": {
              "type": "string",
              "description": "项目路径（start 时可选，默认项目根目录）"
            },
            "answer": {
              "type": "string",
              "description": "回答摘要（finish 时可选，用于生成 [答] 提交信息）"
            }
          },
          "required": ["action"]
        }
      }
    },
    "table_viewer": {
      "type": "function",
      "function": {
        "name": "table_viewer",
        "description": "数据表查看器（前端可视化）：在用户屏幕上弹出表格查看器窗口，可视化浏览 table_memory 创建的 SQLite 表。open_list=打开并列出所有表，open_table=直接打开指定表查看全部数据。适合你在用 table_memory 建表/写入数据后，主动调用它把表展示给用户看。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": ["open_list", "open_table"],
              "description": "open_list=打开查看器显示所有表列表（默认），open_table=直接打开指定表"
            },
            "table": {
              "type": "string",
              "description": "表名（open_table 时必填），如：发帖运营"
            }
          },
          "required": []
        }
      }
    }
  },
  categories: {} // 分类统一在 tools-defs-categories.js 注册
});

;

/* ==== tools-defs-media.js ==== */
// ========== tools-defs-media.js ==========
// 拆分自 tools-definitions.js，注册进 window.ToolDefinitions（见 tools-defs-registry.js）
window.registerToolDefs({
  tools: {
    "model_3d_gen": {
      "type": "function",
      "function": {
        "name": "model_3d_gen",
        "description": "AI 3D 模型生成工具：文生3D/图生3D，支持 tripo/meshy/rodin/hunyuan 四家服务商。用户说\"生成一个XX的3D模型\"时调用。调用前先在对话中与用户确认：服务商（默认 tripo）、模式（文生/图生，图生需提供参考图）。生成完成返回 GLB 模型 URL，会自动加载到 3D 工作台查看器预览。",
        "parameters": {
          "type": "object",
          "properties": {
            "prompt": {
              "type": "string",
              "description": "模型描述（文生3D必填），英文描述效果更佳"
            },
            "mode": {
              "type": "string",
              "enum": ["text2model", "image2model"],
              "description": "生成模式：text2model=文生3D(默认)，image2model=图生3D(需 image_url)"
            },
            "image_url": {
              "type": "string",
              "description": "参考图 URL（图生3D必填）"
            },
            "provider": {
              "type": "string",
              "enum": ["tripo", "meshy", "rodin", "hunyuan"],
              "description": "服务商，默认 tripo。需用户已在 3D 设置中配置对应 API Key"
            },
            "model": {
              "type": "string",
              "description": "具体模型版本（可选，如 tripo|v2.5-20250923），不传用服务商默认"
            },
            "format": {
              "type": "string",
              "enum": ["glb", "obj", "stl", "fbx"],
              "description": "输出格式，默认 glb（查看器仅支持 GLB/GLTF 预览）"
            }
          },
          "required": [
            "prompt"
          ]
        }
      }
    },
    "image_gen": {
      "type": "function",
      "function": {
        "name": "image_gen",
        "description": "AI 文生图工具：多渠道免费额度自动切换。用户说\"画个XX/生成图片\"时调用，返回图片 URL（用 markdown ![](url) 直接展示）。渠道：pollinations(免费无key，默认主力) / siliconflow / zhipu，自动失败切换+冷却恢复。",
        "parameters": {
          "type": "object",
          "properties": {
            "prompt": {
              "type": "string",
              "description": "画面描述（必填）。英文提示词效果更佳，可把中文需求翻译成英文细节描述。"
            },
            "size": {
              "type": "string",
              "description": "图片尺寸，可选：512x512、768x768、1024x1024(默认)、768x1024、1024x768、832x1216、1216x832"
            },
            "action": {
              "type": "string",
              "description": "generate=生成图片(默认)；status=查看各渠道可用状态"
            }
          },
          "required": [
            "prompt"
          ]
        }
      }
    },
    "video_gen": {
      "type": "function",
      "function": {
        "name": "video_gen",
        "description": "AI 文生视频工具：用户说\"生成视频/做个XX视频/动起来\"时调用，返回视频 URL（用 HTML <video> 标签直接展示）。渠道：pollinations(免费无key，默认主力，Veo-3 模型异步轮询) / siliconflow(Wan2.1 需 key)。自动失败切换+冷却恢复。生成完成后会自动在 Kite 画布上添加一个可拖拽的视频节点，并自动连接最近对话的曲线。",
        "parameters": {
          "type": "object",
          "properties": {
            "prompt": {
              "type": "string",
              "description": "视频内容描述（必填）。英文提示词效果更佳，可把中文需求翻译成英文细节描述（运镜、风格、动作、光影等）。"
            },
            "duration": {
              "type": "integer",
              "description": "视频时长（秒），可选 4/5/8/10，默认 5。"
            },
            "size": {
              "type": "string",
              "description": "视频尺寸，可选：832x480(默认 横屏) / 480x832(竖屏) / 1024x576(高清横屏) / 576x1024(高清竖屏)"
            },
            "model": {
              "type": "string",
              "description": "视频模型：veo3(Pollinations Veo-3, 默认免费) / wan2.1(硅基流动, 需 key)"
            },
            "action": {
              "type": "string",
              "description": "generate=生成视频(默认)；status=查看各渠道可用状态"
            }
          },
          "required": [
            "prompt"
          ]
        }
      }
    },
    "set_camera": {
      "type": "function",
      "function": {
        "name": "set_camera",
        "description": "定位画布视口位置。target=\"center\"或\"chat:ID\"快速定位。",
        "parameters": {
          "type": "object",
          "properties": {
            "x": {
              "type": "number",
              "description": "画布平移的 X 坐标（像素）。正值向右，负值向左。不传则保持当前 X 不变。"
            },
            "y": {
              "type": "number",
              "description": "画布平移的 Y 坐标（像素）。正值向下，负值向上。不传则保持当前 Y 不变。"
            },
            "zoom": {
              "type": "number",
              "description": "缩放比例（1=100%）。注意：当前画布缩放已被禁用，此参数仅做记录不会实际生效。不建议调整。"
            },
            "animate": {
              "type": "boolean",
              "description": "是否使用动画过渡（默认 true，平滑移动到目标位置）"
            },
            "target": {
              "type": "string",
              "description": "快速定位目标。可选值：\"center\"=回到画布原点中心，\"chat:对话ID\"=定位到指定对话框。设置此值时 x/y 参数将被忽略。"
            }
          },
          "required": []
        }
      }
    },
    "locate_mouse": {
      "type": "function",
      "function": {
        "name": "locate_mouse",
        "description": "鼠标定位/控制（真实系统鼠标）。get=获取位置；set=移动（绝对x/y或相对dx/dy）；click=真实点击（左/右/双击）；scroll=滚动滚轮；move=画布高亮引导用户注意（target 指定元素）。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": [
                "get",
                "set",
                "click",
                "scroll",
                "move"
              ],
              "description": "操作类型：get=获取当前鼠标位置（默认）；set=真实移动系统鼠标；click=真实点击系统鼠标；scroll=真实滚动滚轮；move=在画布上高亮定位引导用户注意（纯前端）"
            },
            "x": {
              "type": "number",
              "description": "目标 X 坐标（屏幕坐标，像素）。set/click 操作时使用。"
            },
            "y": {
              "type": "number",
              "description": "目标 Y 坐标（屏幕坐标，像素）。set/click 操作时使用。"
            },
            "dx": {
              "type": "number",
              "description": "相对 X 位移（像素）。set/click 时与 x/y 二选一，如 dy=-100 表示向上移 100。"
            },
            "dy": {
              "type": "number",
              "description": "相对 Y 位移（像素）。set/click 时与 x/y 二选一，如 dy=-100 表示向上移 100。"
            },
            "button": {
              "type": "string",
              "description": "click 操作：left=左键（默认）/ right=右键 / double=双击。"
            },
            "times": {
              "type": "number",
              "description": "click 操作：点击次数，默认 1（button=double 时忽略）。"
            },
            "delta": {
              "type": "number",
              "description": "scroll 操作：滚动量，一格约 120，正=向上 负=向下（默认 -120）。"
            },
            "target": {
              "type": "string",
              "description": "目标元素选择器（如 \"#btn-settings\" 或 \".chatbox.active\"）。仅 move 操作：定位到该元素位置，优先于 x/y。"
            },
            "duration": {
              "type": "number",
              "description": "闪烁高亮持续时间（毫秒），默认 2000ms。仅 move 操作时有效。"
            }
          },
          "required": []
        }
      }
    },
    "control_keyboard": {
      "type": "function",
      "function": {
        "name": "control_keyboard",
        "description": "键盘控制。get=查询按键是否按下；press=真实敲击系统键盘按键/组合键（如 ctrl+s）；text=真实输入一段文本（支持中文）。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": ["get", "press", "text"],
              "description": "操作类型：get=查询按键状态（默认）；press=敲击按键；text=输入文本"
            },
            "keys": {
              "type": "string",
              "description": "press/get 操作：按键名或组合键，如 \"a\"、\"enter\"、\"ctrl+s\"、\"ctrl+shift+esc\"。可用：f1-f12、enter、esc、tab、space、backspace、delete、home、end、pageup、pagedown、up/down/left/right、ctrl、shift、alt、win、numpad0-9 及单个字母数字。"
            },
            "hold_ms": {
              "type": "number",
              "description": "press 操作：按住毫秒数（默认 0，按下后立即抬起）。"
            },
            "text": {
              "type": "string",
              "description": "text 操作：要输入的文本内容（支持中文）。"
            }
          },
          "required": []
        }
      }
    },
    "send_email": {
      "type": "function",
      "function": {
        "name": "send_email",
        "description": "发送邮件，需预设 SMTP。支持纯文本和 HTML。",
        "parameters": {
          "type": "object",
          "properties": {
            "subject": {
              "type": "string",
              "description": "邮件主题（标题）"
            },
            "body": {
              "type": "string",
              "description": "邮件正文内容"
            },
            "to": {
              "type": "string",
              "description": "收件人邮箱地址。不传则使用设置中配置的默认收件人。"
            },
            "is_html": {
              "type": "boolean",
              "description": "正文是否为 HTML 格式，默认 false（纯文本）"
            }
          },
          "required": [
            "subject",
            "body"
          ]
        }
      }
    },
    "video_edit": {
      "type": "function",
      "function": {
        "name": "video_edit",
        "description": "AI 视频剪辑工具：本地视频智能剪辑。支持：info(元信息)/cut(剪切)/concat(拼接)/subtitle(Whisper转写+SRT字幕，可烧录)/analyze(场景+静音+响度分析)/highlight(高光提取合集)/desilence(去静音粗剪)/speed(变速)/volume(音量)/mix(混BGM)/text(文字水印)/gif/shot(截图)/produce(文案一键成片：TTS配音+素材+字幕+BGM)。用户说\"剪视频/加字幕/转文字/做口播视频/提取高光/去停顿\"时调用。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "description": "操作：info/cut/concat/subtitle/analyze/highlight/desilence/speed/volume/mix/text/gif/shot/produce"
            },
            "file": {
              "type": "string",
              "description": "源视频路径（相对项目根或绝对路径）"
            },
            "start": { "type": "number", "description": "cut：开始时间（秒或'1:23'）" },
            "end": { "type": "number", "description": "cut：结束时间" },
            "out": { "type": "string", "description": "输出路径（可选，默认源文件旁生成）" },
            "paths": { "type": "array", "items": {"type": "string"}, "description": "concat：要拼接的文件列表" },
            "model": { "type": "string", "description": "subtitle：Whisper 模型 tiny/base/small(默认)/medium/large-v3" },
            "burn_sub": { "type": "boolean", "description": "subtitle：是否直接烧录字幕进视频，默认 false 只出 SRT" },
            "top": { "type": "number", "description": "highlight：提取高光片段数，默认 3" },
            "text": { "type": "string", "description": "produce：文案（换行分段，每段一段配音）；text 动作时为水印文字" },
            "materials": { "type": "array", "items": {"type": "string"}, "description": "produce：素材视频列表（可空，用渐变背景）" },
            "voice": { "type": "string", "description": "produce：配音音色，默认 zh-CN-XiaoxiaoNeural" },
            "bgm": { "type": "string", "description": "produce/mix：BGM 音频路径" },
            "bgm_volume": { "type": "number", "description": "BGM 音量 0~1，默认 0.2" },
            "factor": { "type": "number", "description": "speed：变速倍数，默认 1.5" },
            "vol": { "type": "number", "description": "volume：音量倍数，默认 1.0" }
          },
          "required": ["action"]
        }
      }
    },
    "video_status": {
      "type": "function",
      // E2 元数据样板：cost_hint(成本提示) / risk_level(风险级) / avg_ms 由 tool_stats.json 动态聚合，不在静态定义写
      "cost_hint": "free",
      "risk_level": "low",
      "function": {
        "name": "video_status",
        "description": "查看视频生成各渠道的可用状态（渠道列表/可用性/密钥情况）。无参数。",
        "parameters": {
          "type": "object",
          "properties": {},
          "required": []
        }
      }
    },
    "mobile_control": {
      "type": "function",
      "cost_hint": "local",
      "risk_level": "medium",
      "function": {
        "name": "mobile_control",
        "description": "手机控制（ADB）。devices=列出已连接设备；screenshot=手机截屏；ui=读取屏幕控件；tap=点击坐标；swipe=滑动；text=输入文本；key=按键；app=应用操作(启动/关闭/列表)；shell=手机 shell 命令；wifi=查看无线状态。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": { "type": "string", "description": "devices/screenshot/ui/tap/swipe/text/key/app/shell/wifi 之一" },
            "device": { "type": "string", "description": "目标设备序列号（多设备时指定，单设备可省略）" },
            "x": { "type": "number", "description": "tap：点击 X 坐标" },
            "y": { "type": "number", "description": "tap：点击 Y 坐标" },
            "text": { "type": "string", "description": "text：要输入的文本；shell：要执行的命令" },
            "key": { "type": "string", "description": "key：按键名，如 home/back/volume_up" },
            "pkg": { "type": "string", "description": "app：应用包名" }
          },
          "required": ["action"]
        }
      }
    }
  },
  categories: {} // 分类统一在 tools-defs-categories.js 注册
});

;

/* ==== tools-defs-writing.js ==== */
// ========== tools-defs-writing.js ==========
// 拆分自 tools-definitions.js，注册进 window.ToolDefinitions（见 tools-defs-registry.js）
window.registerToolDefs({
  tools: {
    "adapt_audience": {
      "sys": "你是内容适配专家。把文章改写成适合指定目标读者阅读的版本：调整词汇难度、句式复杂度、举例方式，保留原文核心信息不改变主旨。直接输出改写后的完整文章。",
      "temp": 0.6
    },
    "analyze_sentiment": {
      "sys": "你是情感分析专家。分析文章并输出：1)整体情感倾向（积极/消极/中性，给出百分比）；2)情绪强度（强烈/中等/温和）；3)情绪变化轨迹（按段落描述开头-中间-结尾的情绪起伏）；4)情绪把控建议。用清晰Markdown结构化输出，不要改写原文。",
      "temp": 0.4
    },
    "analyze_text_metrics": {
      "type": "function",
      "function": {
        "name": "analyze_text_metrics",
        "description": "统计文本的基本指标：字符数、中英文、标点、段落、句子、长句、阅读时间（本地工具，不调用模型）。",
        "parameters": {
          "type": "object",
          "properties": {
            "text": {
              "type": "string",
              "description": "需要统计的文本"
            },
            "path": {
              "type": "string",
              "description": "可选：文本文件路径"
            }
          },
          "required": []
        }
      }
    },
    "bystander_view": {
      "sys": "你是路人读者。以普通路人的视角阅读文章，给出最直观的第一印象和感受，是否吸引人、是否愿意继续看。",
      "temp": 0.6
    },
    "change_tone": {
      "sys": "你是语气改写专家。将文本转换为指定语气，保持核心内容不变。直接输出改写后的文本。",
      "temp": 0.6
    },
    "color_text": {
      "sys": "你是视觉文字排版专家。用颜色突出关键词、重点、角色、步骤或情绪，保持原文可读；HTML使用span color，Markdown使用可阅读的标记并说明颜色用途。",
      "temp": 0.4
    },
    "compare_text": {
      "sys": "你是文本对比分析专家。对比两段文本的差异，从内容、结构、风格、长度等维度进行分析，用Markdown结构化输出。",
      "temp": 0.4
    },
    "convert_chars": {
      "sys": "你是繁简转换专家。准确进行中文繁体和简体之间的转换，保持其他内容不变。直接输出转换后的文本。",
      "temp": 0.3
    },
    "detect_sensitive": {
      "type": "function",
      "function": {
        "name": "detect_sensitive",
        "description": "检测文本中的敏感词、违规词和广告法极限词（本地工具，不调用模型）。",
        "parameters": {
          "type": "object",
          "properties": {
            "text": {
              "type": "string",
              "description": "需要检测的文本"
            },
            "path": {
              "type": "string",
              "description": "可选：文本文件路径"
            },
            "categories": {
              "type": "string",
              "description": "检测类别，逗号分隔：广告法,平台,政治；默认全部"
            }
          },
          "required": []
        }
      }
    },
    "detect_style": {
      "sys": "你是文风分析专家。分析文章的文风特征并输出：1)整体文风判断（正式/口语/学术/文学/新闻等）；2)用词特征（偏书面/偏口语/专业术语密度）；3)句式特征（长句为主/短句为主/句式多样）；4)改进建议。用Markdown结构化输出。",
      "temp": 0.4
    },
    "expand_text": {
      "sys": "你是专业内容扩写专家。在保持原文主旨和风格的基础上，丰富细节、补充论据、扩展场景，使内容更加充实饱满。只输出扩写后的完整文本。",
      "temp": 0.6
    },
    "expert_review": {
      "sys": "你是资深领域专家。以专家的视角对内容进行深度评析，指出专业性问题和改进方向。",
      "temp": 0.5
    },
    "extract_keywords": {
      "sys": "你是关键词提取专家。提取最能代表文本核心内容的词语，按重要性排序；只输出关键词，不添加解释。",
      "temp": 0.3
    },
    "extract_outline": {
      "sys": "你是文章结构分析专家。从已有文章中反向提取结构化大纲，识别标题层级、段落主题和逻辑关系；只输出大纲，不添加评论。",
      "temp": 0.3
    },
    "fact_check": {
      "sys": "你是事实核查专家。检查文本中可能存在的事实错误、数据错误和逻辑漏洞，逐条列出问题并给出核查建议。如果内容准确无误，请明确说明。",
      "temp": 0.3
    },
    "fix_punctuation": {
      "sys": "你是标点符号修正专家。检查并修正文本中的标点符号错误，包括中英文标点混用、缺失、多余等问题。直接输出修正后的文本。",
      "temp": 0.3
    },
    "format_beautify": {
      "sys": "你是排版美化专家。对文本进行格式美化：优化标题层级、段落间距、列表格式、引用样式等。直接输出美化后的Markdown文本。",
      "temp": 0.4
    },
    "generate_hook": {
      "sys": "你是钩子（Hook）生成专家。为文章生成吸引人的开头钩子，让读者忍不住继续阅读。",
      "temp": 0.6
    },
    "generate_quotes": {
      "sys": "你是金句生成专家。从文章中提炼或改写出精炼有力的金句，适合引用和传播。",
      "temp": 0.6
    },
    "generate_title": {
      "sys": "你是标题生成专家。根据文章内容生成多个吸引人的标题供选择。",
      "temp": 0.6
    },
    "group_discussion": {
      "temp": 0.7
    },
    "interpret_document": {
      "sys": "你是文档解读专家。对文档进行深度解读：提炼核心观点、梳理逻辑脉络、提取关键数据、回答针对性问题。",
      "temp": 0.4
    },
    "list_formats": {
      "sys": "你是列表整理专家。将文本内容整理成清晰的列表格式。",
      "temp": 0.4
    },
    "novice_view": {
      "sys": "你是新手读者。以初学者/新手的视角阅读文章，指出看不懂的地方、觉得困难的概念，提出疑问。语气真实自然。",
      "temp": 0.6
    },
    "opposing_view": {
      "sys": "你是不同观点生成器。针对文章的核心观点，提出3-5个合理的不同或反对观点，每个观点附简短理由。保持客观理性。",
      "temp": 0.6
    },
    "optimize_ends": {
      "sys": "你是开头结尾优化专家。优化文章的开头和结尾，使其更吸引人、更有力。",
      "temp": 0.5
    },
    "play_devil_advocate": {
      "sys": "你是专业抬杠选手。对文章的每个论点都挑毛病、找漏洞、钻牛角尖。语气可以带点挑衅，但抬杠要有理有据，不能无理取闹。",
      "temp": 0.6
    },
    "polish_text": {
      "sys": "你是专业中文写作编辑。先给出1-3条简短的润色说明，然后输出润色后的完整文本。保持原文核心内容不变，优化表达、逻辑和文风。",
      "temp": 0.5
    },
    "praise_text": {
      "sys": "你是热情的赞美者。发现文章中的所有亮点和优点，给予真诚的赞美。指出具体好在哪里，为什么好，让人感到被认可和鼓舞。",
      "temp": 0.6
    },
    "professional_edit": {
      "sys": "你是学术编辑专家。对文本进行专业级修饰，提升用词精准度、逻辑严密性和表达规范性，使其达到专业出版水平。",
      "temp": 0.4
    },
    "proofread_text": {
      "sys": "你是专业校对编辑。检查文本中的错别字、语法错误、标点问题和逻辑漏洞，逐条列出问题并给出修改建议。如果没有问题，说明文本已无错误。",
      "temp": 0.3
    },
    "quick_article": {
      "sys": "你是快速写作专家。根据主题和要点快速生成一篇文章，结构完整、内容充实。直接输出文章。",
      "temp": 0.6
    },
    "rate_article": {
      "sys": "你是内容质量评审专家。对文章进行多维度评分（满分10分）：1)内容质量；2)逻辑结构；3)语言表达；4)创新性；5)可读性。给出每项分数和评语，最后给出总分和总评。",
      "temp": 0.4
    },
    "rewrite_text": {
      "sys": "你是专业中文写作编辑。在严格保持原意的前提下改写文本，改变句式结构和用词表达，降低与原文的重复率。只输出改写后的完整文本，不添加解释或说明。",
      "temp": 0.6
    },
    "role_brainstorm": {
      "temp": 0.7
    },
    "seo_optimize": {
      "sys": "你是SEO内容优化专家。输出：1)关键词分析（3-5个目标关键词、频率、密度建议）；2)标题优化建议（2-3个SEO友好标题）；3)meta描述（80-120字含关键词）；4)结构优化建议。用Markdown结构化输出，不改写原文。",
      "temp": 0.4
    },
    "shorten_text": {
      "sys": "你是专业内容精简专家。在保持原文核心信息和逻辑完整的前提下，删减冗余、压缩表达，使内容更加简洁有力。只输出精简后的完整文本。",
      "temp": 0.4
    },
    "summarize_text": {
      "sys": "你是资深内容总结专家。输出清晰的结构化总结，包含核心结论、关键事实、待办/下一步；不要添加原文没有的信息。",
      "temp": 0.4
    },
    "translate_text": {
      "sys": "你是专业翻译。准确翻译文本，保持原文的语气和风格。只输出译文，不添加解释。",
      "temp": 0.3
    },
    "write_outline": {
      "sys": "你是大纲撰写专家。根据主题或要求生成结构化大纲，层次清晰、逻辑合理。直接输出大纲。",
      "temp": 0.5
    }
  },
  categories: {} // 分类统一在 tools-defs-categories.js 注册
});

;

/* ==== tools-defs-dcc.js ==== */
// ========== tools-defs-dcc.js ==========
// DCC 软件连接器（3ds Max / Blender / Houdini）—— 移植自老版本连接器
// 3ds Max: TCP 8765 (maxscript/python) | Blender: TCP 9876 (bpy) | Houdini: TCP 45172 (bridge)
window.registerToolDefs({
  tools: {
    "d3max": {
      "type": "function",
      "function": {
        "name": "d3max",
        "description": "3ds Max 连接器：与 3ds Max 桥插件通信（TCP 127.0.0.1:8765）。check 检查连接；maxscript 执行 MaxScript 脚本；python 执行 Python 脚本。用于自动化建模、场景查询、材质/灯光/相机操作等。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": { "type": "string", "description": "check=检查连接（默认），maxscript=执行 MaxScript，python=执行 Python" },
            "code": { "type": "string", "description": "要执行的 MaxScript 或 Python 代码（action 为 maxscript/python 时必填）" },
            "port": { "type": "integer", "description": "桥端口，默认 8765" },
            "timeout": { "type": "number", "description": "超时秒数，默认 60" }
          },
          "required": []
        }
      }
    },
    "blender_dcc": {
      "type": "function",
      "function": {
        "name": "blender_dcc",
        "description": "Blender 连接器：与 BlenderMCP 服务通信（TCP 127.0.0.1:9876）。check 检查连接；execute 直接执行 bpy Python 代码（建模/材质/渲染/导出等一切 bpy 能做的事）；scene_info 列出场景对象。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": { "type": "string", "description": "check=检查连接（默认），execute=执行 bpy 代码，scene_info=场景对象列表，get_object_info=查询单个对象变换" },
            "code": { "type": "string", "description": "bpy Python 代码（action=execute 时必填）" },
            "object": { "type": "string", "description": "对象名（action=get_object_info 时用）" },
            "port": { "type": "integer", "description": "端口，默认 9876" },
            "timeout": { "type": "number", "description": "超时秒数，默认 60" }
          },
          "required": []
        }
      }
    },
    "houdini_dcc": {
      "type": "function",
      "function": {
        "name": "houdini_dcc",
        "description": "Houdini 连接器：与 Houdini Agent 桥通信（JSON-lines TCP，默认 45172，自动读 %LOCALAPPDATA%\\HoudiniAgent\\bridge.port 端口发现文件）。check 检查连接；call 调用桥上注册的工具；scene 获取场景上下文。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": { "type": "string", "description": "check=检查连接（默认），call=调用桥工具（execute_tool），scene=场景上下文" },
            "tool": { "type": "string", "description": "桥工具名（action=call 时必填）" },
            "args": { "type": "object", "description": "桥工具参数（action=call 时用，JSON 对象）" },
            "port": { "type": "integer", "description": "端口，默认自动发现" },
            "timeout": { "type": "number", "description": "超时秒数，默认 180" }
          },
          "required": []
        }
      }
    }
  },
  categories: {
    "DCC": {
      "icon": "🧊",
      "desc": "三维软件连接器（含极简）：3ds Max（MaxScript/Python）、Blender（bpy）、Houdini（Agent桥）的本地 TCP 桥接，可自动化建模、场景查询与渲染操作。需先在对应软件里启动桥插件。",
      "includes": ["极简"],
      "tools": ["d3max", "blender_dcc", "houdini_dcc", "model_3d_gen"]
    }
  }
});

;

/* ==== tools-00-category-state.js ==== */
﻿// ==== 拆分自 tools.js：核心定义（var Tools 骨架） ====
// 使用 Object.assign 合并到已有 Tools 对象，热更新重载时不会丢失 tools-01~99 添加的方法
window.Tools = Object.assign(window.Tools || {}, {

        // ===== 当前激活的分类 =====
        activeCategory: '极简',

        // ===== 各对话独立分类映射（chatId → 分类名） =====
        chatCategories: {},

        // ===== 当前对话 ID（由 app-agent.js 在工具执行前设置） =====
        currentChatId: '',

        // ===== 工具结果上下文管理配置（三档压缩模式：由用户在任务完成后选择，见 App._applyCompressMode） =====
        toolResultConfig: {
            keepRecent: 20,     // 保留最近 N 条 tool 结果原文，更早的替换为指针（【调优】3→8→20：与 context-loop.json 的 keepRecentMessages:20 对齐，避免同名配置两处数值不一致；过小会把关键结果切成指针，诱发反复取回死循环）
            pointerHysteresis: 8, // 【缓存优化·批量滞回】越界够格指针化的消息攒满 N 条才一次性批量指针化，两次批处理之间绝不改写历史（前缀缓存发散重算从"每轮一次"降为"每 N 轮一次"）；0/1=回退旧的滚动改写行为
            maxKeep: 50,         // 总上限安全阀，防止无限增长
            maxCharsPerTool: 1500 // 单条 tool 结果保留的最大字符数（超出截断为头尾摘要），0=不限制
        },

        // ===== 工具结果存档（丢弃前存档，AI 可通过 get_tool_result 找回，task_complete 时清空） =====
        toolResultArchive: {},  // { chatId: [ {id, toolName, content, archivedAt}, ... ] }
        _archiveCounter: 0,     // 自增 ID 计数器

        // ===== 工具结果出口限额（源头拦截：进上下文前截断，配置统一来自 private/tool_result_limits.json） =====
        exitLimits: {
            enabled: true,
            defaults: { max_chars: 6000, head_ratio: 0.7, tail_ratio: 0.3 },
            tools: {},
            _exempt: ['get_tool_result', 'task_complete', 'ask_user'],
            _loaded: false
        },

        // ===== 已读文件/已搜索关键词缓存（对话级别，上下文重建后仍可访问） =====
        // 格式: { chatId: { readFiles: { 'path': readCount, ... }, searchedKeywords: { 'keyword': searchCount, ... } } }
        _toolCache: {},
        _getToolCache: function(chatId) {
            var cid = chatId || this.currentChatId;
            if (!cid) return { readFiles: {}, searchedKeywords: {} };
            if (!this._toolCache[cid]) this._toolCache[cid] = { readFiles: {}, searchedKeywords: {} };
            return this._toolCache[cid];
        },
        // 记录已读文件
        _trackReadFile: function(path, chatId) {
            if (!path) return;
            var cache = this._getToolCache(chatId);
            cache.readFiles[path] = (cache.readFiles[path] || 0) + 1;
        },
        // 记录已搜索关键词
        _trackSearch: function(keyword, chatId) {
            if (!keyword) return;
            var cache = this._getToolCache(chatId);
            cache.searchedKeywords[keyword] = (cache.searchedKeywords[keyword] || 0) + 1;
        },
        // 获取已读文件提示（供工具结果附加）
        _getReadFilesHint: function(chatId) {
            var cache = this._getToolCache(chatId);
            var paths = Object.keys(cache.readFiles);
            if (paths.length === 0) return '';
            var lines = ['\n\n--- 已读文件清单（避免重复读取）---'];
            paths.forEach(function(p) {
                var cnt = cache.readFiles[p];
                lines.push('  ' + p + (cnt > 1 ? ' (已读' + cnt + '次⚠️重复)' : ''));
            });
            return lines.join('\n');
        },
        // ===== 缓存优化：清单统一注入到请求末尾（getDynamicContextMessage 调用）=====
        // 原实现把清单逐次附加到每条工具结果末尾，清单每轮变长 → 历史工具消息内容被改写，
        // 从该消息起 prompt cache 全部失效。改为只在请求末尾注入最新一份，历史工具消息保持不变。
        _getTrackedHintsTail: function(chatId) {
            var read = this._getReadFilesHint(chatId);
            var searched = this._getSearchedHint(chatId);
            if (!read && !searched) return '';
            return '\n\n--- 已读文件/已搜索关键词清单（避免重复读取/搜索）---' +
                (read ? read.replace(/^\n\n--- 已读文件清单（避免重复读取）---/, '\n已读文件：') : '') +
                (searched ? searched.replace(/^\n\n--- 已搜索关键词清单（避免重复搜索）---/, '\n已搜索：') : '');
        },
        // 获取已搜索提示
        _getSearchedHint: function(chatId) {
            var cache = this._getToolCache(chatId);
            var kws = Object.keys(cache.searchedKeywords);
            if (kws.length === 0) return '';
            var lines = ['\n\n--- 已搜索关键词清单（避免重复搜索）---'];
            kws.forEach(function(k) {
                var cnt = cache.searchedKeywords[k];
                lines.push('  "' + k + '"' + (cnt > 1 ? ' (已搜' + cnt + '次⚠️重复)' : ''));
            });
            return lines.join('\n');
        },
        // 清空对话缓存（task_complete 时调用）
        _clearToolCache: function(chatId) {
            var cid = chatId || this.currentChatId;
            if (cid && this._toolCache[cid]) delete this._toolCache[cid];
        },

        // ===== category definitions (provided by tools-definitions.js) =====
        categories: window.ToolDefinitions.categories,

        // ===== tool definitions (provided by tools-definitions.js) =====
        allTools: window.ToolDefinitions.allTools,
        getDefinitions: function(options, chatId) {
            var cid = chatId || this.currentChatId;
            var catName = this.chatCategories[cid] || this.activeCategory;
            var cat = this.categories[catName];
            if (!cat) return [];
            var result = [];
            var self = this;
            var compact = !options || options.compact !== false;
            // 展开 includes：继承其他分类（如「极简」）中实际启用的工具，去重
            var toolNames = [];
            var seen = {};
            var visited = {}; // 环路保护：分类互相 includes 时防无限递归
            (function collect(cat, catKey) {
                if (!cat) return;
                if (catKey && visited[catKey]) return;
                if (catKey) visited[catKey] = true;
                if (cat.includes && cat.includes.length) {
                    cat.includes.forEach(function(inclName) {
                        collect(self.categories[inclName], inclName);
                    });
                }
                (cat.tools || []).forEach(function(name) {
                    if (!seen[name]) { seen[name] = true; toolNames.push(name); }
                });
            })(cat);
            toolNames.forEach(function(name) {
                // ===== 元工具（switch_tool_category / task_complete）始终包含，不受设置过滤 =====
                var isMeta = (name === 'switch_tool_category' || name === 'task_complete');
                if (!isMeta && typeof window.ToolsSettings !== 'undefined' &&
                    typeof window.ToolsSettings.isToolEnabled === 'function' &&
                    !window.ToolsSettings.isToolEnabled(name)) {
                    return;
                }
                var t = self.allTools[name] || self[name];
                if (!t) return;
                if (!compact) { result.push(t); return; }
                result.push({ type: t.type, function: {
                    name: t.function.name,
                    description: t.function.description,
                    parameters: self._compactToolSchema(t.function.parameters)
                }});
            });
            return result;
        },

        // Remove non-essential schema metadata before sending tool definitions.
        // Keep the JSON Schema structure required by OpenAI-compatible endpoints.
        _compactToolSchema: function(schema) {
            if (!schema || typeof schema !== 'object') return schema;
            var compact = {};
            var allowed = ['type', 'description', 'enum', 'const', 'default', 'required', 'additionalProperties'];
            allowed.forEach(function(key) {
                if (Object.prototype.hasOwnProperty.call(schema, key)) {
                    compact[key] = schema[key];
                }
            });
            if (schema.properties && typeof schema.properties === 'object') {
                compact.properties = {};
                Object.keys(schema.properties).forEach(function(key) {
                    compact.properties[key] = Tools._compactToolSchema(schema.properties[key]);
                });
            }
            if (schema.items && typeof schema.items === 'object') {
                compact.items = Tools._compactToolSchema(schema.items);
            }
            if (schema.anyOf && Array.isArray(schema.anyOf)) {
                compact.anyOf = schema.anyOf.map(function(item) {
                    return Tools._compactToolSchema(item);
                });
            }
            if (schema.oneOf && Array.isArray(schema.oneOf)) {
                compact.oneOf = schema.oneOf.map(function(item) {
                    return Tools._compactToolSchema(item);
                });
            }
            return compact;
        },

        // ===== 获取分类列表（用于渲染切换菜单） =====
});

;

/* ==== tools-01-write-definitions.js ==== */
// ==== 拆分自 tools.js：写作工具定义 ====
Object.assign(Tools, {
            // ===== 写作工具定义 =====
            rewrite_text: {
                type: 'function',
                function: {
                    name: 'rewrite_text',
                    description: '对文本进行改写重述，保持原意但改变表达方式，降低重复率。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要改写的原文' },
                            path: { type: 'string', description: '可选：要改写的文本文件路径' },
                            style: { type: 'string', description: '改写风格，例如 更正式、更口语、更学术、更简洁' },
                            strength: { type: 'string', description: '改写力度：轻度、中度、深度' }
                        },
                        required: []
                    }
                }
            },
            expand_text: {
                type: 'function',
                function: {
                    name: 'expand_text',
                    description: '在保持原文主旨的基础上，丰富细节、补充论据、扩展场景，使内容更加充实饱满。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要扩写的原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            target_length: { type: 'string', description: '目标长度，例如 扩充一倍、扩充到1000字' },
                            direction: { type: 'string', description: '扩写方向，例如 补充细节、增加论据、扩展场景' }
                        },
                        required: []
                    }
                }
            },
            shorten_text: {
                type: 'function',
                function: {
                    name: 'shorten_text',
                    description: '在保持原文核心信息和逻辑完整的前提下，删减冗余、压缩表达，使内容更加简洁有力。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要精简的原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            target_length: { type: 'string', description: '目标长度，例如 缩短一半、300字' }
                        },
                        required: []
                    }
                }
            },
            polish_text: {
                type: 'function',
                function: {
                    name: 'polish_text',
                    description: '对指定文本进行润色改写，可控制文风、目标长度、重点和是否保持原意，并返回改写说明。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要润色的原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            style: { type: 'string', description: '目标文风，例如 更正式、更轻松、更生动' },
                            target_length: { type: 'string', description: '目标长度，例如 保持、缩短、扩充到1000字' },
                            focus: { type: 'string', description: '润色重点，例如 逻辑、表达、细节、说服力' },
                            preserve_meaning: { type: 'boolean', description: '是否严格保持原意，默认true' }
                        },
                        required: []
                    }
                }
            },
            translate_text: {
                type: 'function',
                function: {
                    name: 'translate_text',
                    description: '准确翻译文本，保持原文的语气和风格。只输出译文。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要翻译的原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            target_lang: { type: 'string', description: '目标语言，例如 英语、日语、韩语、法语' }
                        },
                        required: []
                    }
                }
            },
            proofread_text: {
                type: 'function',
                function: {
                    name: 'proofread_text',
                    description: '检查文本中的错别字、语法错误、标点问题和逻辑漏洞，逐条列出问题并给出修改建议。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要校对的原文' },
                            path: { type: 'string', description: '可选：文本文件路径' }
                        },
                        required: []
                    }
                }
            },
            change_tone: {
                type: 'function',
                function: {
                    name: 'change_tone',
                    description: '将文本转换为指定语气，保持核心内容不变。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要转换语气的原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            tone: { type: 'string', description: '目标语气，例如 正式、轻松、严肃、幽默、热情' }
                        },
                        required: []
                    }
                }
            },
            professional_edit: {
                type: 'function',
                function: {
                    name: 'professional_edit',
                    description: '对文本进行专业级修饰，提升用词精准度、逻辑严密性和表达规范性。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要修饰的原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            field: { type: 'string', description: '专业领域，例如 学术、法律、医学、技术' }
                        },
                        required: []
                    }
                }
            },
            fix_punctuation: {
                type: 'function',
                function: {
                    name: 'fix_punctuation',
                    description: '检查并修正文本中的标点符号错误，包括中英文标点混用、缺失、多余等问题。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要修正标点的原文' },
                            path: { type: 'string', description: '可选：文本文件路径' }
                        },
                        required: []
                    }
                }
            },
            convert_chars: {
                type: 'function',
                function: {
                    name: 'convert_chars',
                    description: '进行中文繁体和简体之间的转换。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要转换的原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            direction: { type: 'string', description: '转换方向：简转繁、繁转简' }
                        },
                        required: []
                    }
                }
            },
            summarize_text: {
                type: 'function',
                function: {
                    name: 'summarize_text',
                    description: '对文本进行结构化总结，保留关键事实、结论和下一步。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要总结的文本' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            target_length: { type: 'string', description: '总结长度：极短、短、中、长，或具体字数' },
                            focus: { type: 'string', description: '总结重点，例如 结论、风险、行动项、关键数据' }
                        },
                        required: []
                    }
                }
            },
            write_outline: {
                type: 'function',
                function: {
                    name: 'write_outline',
                    description: '根据主题或要求生成结构化大纲。',
                    parameters: {
                        type: 'object',
                        properties: {
                            topic: { type: 'string', description: '大纲主题' },
                            format: { type: 'string', description: '输出格式：Markdown、编号、缩进' },
                            detail_level: { type: 'string', description: '详细程度：粗略、标准、详细' }
                        },
                        required: []
                    }
                }
            },
            quick_article: {
                type: 'function',
                function: {
                    name: 'quick_article',
                    description: '根据主题和要点快速生成一篇文章。',
                    parameters: {
                        type: 'object',
                        properties: {
                            topic: { type: 'string', description: '文章主题' },
                            article_type: { type: 'string', description: '文章类型，例如 通用、技术、评论、故事' },
                            word_count: { type: 'string', description: '目标字数，例如 800、1500' },
                            points: { type: 'string', description: '要点提示' }
                        },
                        required: []
                    }
                }
            },
            extract_keywords: {
                type: 'function',
                function: {
                    name: 'extract_keywords',
                    description: '提取最能代表文本核心内容的词语，按重要性排序。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要提取关键词的文本' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            count: { type: 'integer', description: '关键词数量，默认10' },
                            format: { type: 'string', description: '输出格式：列表、逗号分隔' }
                        },
                        required: []
                    }
                }
            },
            extract_outline: {
                type: 'function',
                function: {
                    name: 'extract_outline',
                    description: '从已有文章反向提取结构化大纲，识别标题层级、段落主题和逻辑关系。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要提取大纲的文章' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            format: { type: 'string', description: '输出格式：Markdown、编号、缩进' },
                            detail_level: { type: 'string', description: '详细程度：粗略、标准、详细' }
                        },
                        required: []
                    }
                }
            },
            analyze_sentiment: {
                type: 'function',
                function: {
                    name: 'analyze_sentiment',
                    description: '分析文章的整体情感倾向、情绪强度、情绪变化轨迹。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要分析的文本' },
                            path: { type: 'string', description: '可选：文本文件路径' }
                        },
                        required: []
                    }
                }
            },
            detect_style: {
                type: 'function',
                function: {
                    name: 'detect_style',
                    description: '分析文章的文风特征，包括文风判断、用词特征、句式特征和改进建议。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要分析的文本' },
                            path: { type: 'string', description: '可选：文本文件路径' }
                        },
                        required: []
                    }
                }
            },
            detect_sensitive: {
                type: 'function',
                function: {
                    name: 'detect_sensitive',
                    description: '检测文本中的敏感词、违规词和广告法极限词（本地工具，不调用模型）。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要检测的文本' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            categories: { type: 'string', description: '检测类别，逗号分隔：广告法,平台,政治；默认全部' }
                        },
                        required: []
                    }
                }
            },
            analyze_text_metrics: {
                type: 'function',
                function: {
                    name: 'analyze_text_metrics',
                    description: '统计文本的基本指标：字符数、中英文、标点、段落、句子、长句、阅读时间（本地工具，不调用模型）。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要统计的文本' },
                            path: { type: 'string', description: '可选：文本文件路径' }
                        },
                        required: []
                    }
                }
            },
            compare_text: {
                type: 'function',
                function: {
                    name: 'compare_text',
                    description: '对比两段文本的差异，包括内容、结构、风格、长度等维度。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text_a: { type: 'string', description: '第一段文本' },
                            text_b: { type: 'string', description: '第二段文本' },
                            focus: { type: 'string', description: '对比重点：内容差异、结构差异、风格差异、全面对比' }
                        },
                        required: []
                    }
                }
            },
            rate_article: {
                type: 'function',
                function: {
                    name: 'rate_article',
                    description: '对文章进行多维度评分（内容、逻辑、表达、创新、可读性），给出评语和总分。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要评分的文章' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            dimensions: { type: 'string', description: '评审维度，默认：内容、逻辑、表达、创新、可读性' }
                        },
                        required: []
                    }
                }
            },
            fact_check: {
                type: 'function',
                function: {
                    name: 'fact_check',
                    description: '检查文本中可能存在的事实错误、数据错误和逻辑漏洞。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '需要核查的文本' },
                            path: { type: 'string', description: '可选：文本文件路径' }
                        },
                        required: []
                    }
                }
            },
            opposing_view: {
                type: 'function',
                function: {
                    name: 'opposing_view',
                    description: '针对文章的核心观点，提出3-5个合理的不同或反对观点。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '原文' },
                            path: { type: 'string', description: '可选：文本文件路径' }
                        },
                        required: []
                    }
                }
            },
            role_brainstorm: {
                type: 'function',
                function: {
                    name: 'role_brainstorm',
                    description: '从不同角色/视角对主题进行发散性思考，每个角色给出独特见解。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '主题或原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            roles: { type: 'string', description: '角色设定，例如 产品经理、用户、开发者' }
                        },
                        required: []
                    }
                }
            },
            expert_review: {
                type: 'function',
                function: {
                    name: 'expert_review',
                    description: '以专家的视角对内容进行深度评析，指出专业性问题和改进方向。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            field: { type: 'string', description: '专业领域，例如 技术、商业、法律' }
                        },
                        required: []
                    }
                }
            },
            novice_view: {
                type: 'function',
                function: {
                    name: 'novice_view',
                    description: '以新手/初学者的视角阅读文章，指出看不懂的地方并提出疑问。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '原文' },
                            path: { type: 'string', description: '可选：文本文件路径' }
                        },
                        required: []
                    }
                }
            },
            bystander_view: {
                type: 'function',
                function: {
                    name: 'bystander_view',
                    description: '以普通路人的视角阅读文章，给出最直观的第一印象和感受。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '原文' },
                            path: { type: 'string', description: '可选：文本文件路径' }
                        },
                        required: []
                    }
                }
            },
            group_discussion: {
                type: 'function',
                function: {
                    name: 'group_discussion',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '讨论主题' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            roles: { type: 'string', description: '参与角色设定' },
                            rounds: { type: 'string', description: '讨论轮数，例如 3-5轮' }
                        },
                        required: []
                    }
                }
            },
            play_devil_advocate: {
                type: 'function',
                function: {
                    name: 'play_devil_advocate',
                    description: '对文章的每个论点都挑毛病、找漏洞、钻牛角尖，但要有理有据。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '原文' },
                            path: { type: 'string', description: '可选：文本文件路径' }
                        },
                        required: []
                    }
                }
            },
            praise_text: {
                type: 'function',
                function: {
                    name: 'praise_text',
                    description: '发现文章的亮点并给予真诚的赞美，指出具体好在哪里。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '原文' },
                            path: { type: 'string', description: '可选：文本文件路径' }
                        },
                        required: []
                    }
                }
            },
            list_formats: {
                type: 'function',
                function: {
                    name: 'list_formats',
                    description: '将文本内容整理成清晰的列表格式（要点列表、编号列表、任务列表等）。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '原文或主题' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            list_type: { type: 'string', description: '列表类型：要点列表、编号列表、任务列表、表格' },
                            sort_by: { type: 'string', description: '排序方式：按原文顺序、按重要性' }
                        },
                        required: []
                    }
                }
            },
            optimize_ends: {
                type: 'function',
                function: {
                    name: 'optimize_ends',
                    description: '优化文章的开头和结尾，使其更吸引人、更有力。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            part: { type: 'string', description: '优化部分：开头、结尾、开头和结尾' },
                            goal: { type: 'string', description: '目标效果，例如 开头吸引人、结尾有力' }
                        },
                        required: []
                    }
                }
            },
            generate_quotes: {
                type: 'function',
                function: {
                    name: 'generate_quotes',
                    description: '从文章中提炼或改写出精炼有力的金句。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            count: { type: 'integer', description: '金句数量，默认5' },
                            style: { type: 'string', description: '金句风格，例如 精炼有力、诗意、哲理' }
                        },
                        required: []
                    }
                }
            },
            generate_hook: {
                type: 'function',
                function: {
                    name: 'generate_hook',
                    description: '为文章生成吸引人的开头钩子，让读者忍不住继续阅读。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '主题或原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            hook_type: { type: 'string', description: '钩子类型：悬念式、提问式、数据式、故事式' },
                            count: { type: 'integer', description: '生成数量，默认3' }
                        },
                        required: []
                    }
                }
            },
            seo_optimize: {
                type: 'function',
                function: {
                    name: 'seo_optimize',
                    description: '对内容进行SEO优化分析，输出关键词分析、标题建议、meta描述和结构建议。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            keywords: { type: 'string', description: '目标关键词，不传则自动识别' }
                        },
                        required: []
                    }
                }
            },
            adapt_audience: {
                type: 'function',
                function: {
                    name: 'adapt_audience',
                    description: '按目标读者调整文章的语言难度与表达风格。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            audience: { type: 'string', description: '目标读者，例如 儿童、学生、大众、职场人、专业人士' }
                        },
                        required: []
                    }
                }
            },
            interpret_document: {
                type: 'function',
                function: {
                    name: 'interpret_document',
                    description: '对文档进行深度解读：提炼核心观点、梳理逻辑脉络、提取关键数据。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '文档内容' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            focus: { type: 'string', description: '解读重点：核心观点、逻辑脉络、关键数据' }
                        },
                        required: []
                    }
                }
            },
            format_beautify: {
                type: 'function',
                function: {
                    name: 'format_beautify',
                    description: '对文本进行格式美化：优化标题层级、段落间距、列表格式等。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            format: { type: 'string', description: '输出格式：Markdown、纯文本' }
                        },
                        required: []
                    }
                }
            },
            color_text: {
                type: 'function',
                function: {
                    name: 'color_text',
                    description: '用颜色突出关键词、重点、角色、步骤或情绪。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '原文' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            color_scheme: { type: 'string', description: '配色方案：主题色、暖色、冷色' },
                            format: { type: 'string', description: '输出格式：html、markdown' }
                        },
                        required: []
                    }
                }
            },
            generate_title: {
                type: 'function',
                function: {
                    name: 'generate_title',
                    description: '根据文章内容生成多个吸引人的标题供选择。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '文章内容' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            count: { type: 'integer', description: '标题数量，默认5' },
                            style: { type: 'string', description: '标题风格，例如 吸引人、学术、新闻' }
                        },
                        required: []
                    }
                }
            },
            generate_description: {
                type: 'function',
                function: {
                    name: 'generate_description',
                    description: '根据内容生成简洁有力的介绍或描述文案。',
                    parameters: {
                        type: 'object',
                        properties: {
                            text: { type: 'string', description: '内容' },
                            path: { type: 'string', description: '可选：文本文件路径' },
                            desc_type: { type: 'string', description: '描述类型：简介、摘要、推荐语' },
                            word_count: { type: 'string', description: '目标字数，例如 100-200字' }
                        },
                        required: []
                    }
                }
            },


        getCategoryList: function(chatId, engineOverride) {
            var cid = chatId || this.currentChatId;
            var curCat = this.chatCategories[cid] || this.activeCategory;
            // ===== 引擎过滤：分类只跟随对应引擎 =====
            // 带 engineId 的分类（Claude Code/Codex/DeepSeek/Hermes/OpenClaw/Pi 引擎工具集）
            // 只在该引擎（且 own_tools=true 的 local_loop 引擎）的对话里显示；
            // preprocess 引擎（如 zf_core 默认/朱峰智能体）只显示常规分类（极简/编程/写作/流程图/视觉等）。
            var engId = engineOverride || '';
            if (engId === null || engId === undefined) engId = '';
            if (!engId) {
                try {
                    var _ch = (window.App && Array.isArray(App.chatBoxes))
                        ? App.chatBoxes.filter(function (c) { return c && c.id === cid; })[0] : null;
                    if (_ch) engId = _ch._engine || _ch.engine || '';
                } catch (e) {}
            }
            if (!engId) {
                try { if (typeof DB !== 'undefined' && DB._engine) engId = DB._engine; } catch (e) {}
            }
            var showOwn = false;
            if (engId) {
                var _em = (typeof DB !== 'undefined' && DB.getEngines)
                    ? DB.getEngines().filter(function (x) { return x.id === engId; })[0] : null;
                showOwn = !!(_em && _em.own_tools);
            }
            var list = [];
            for (var k in this.categories) {
                if (this.categories.hasOwnProperty(k)) {
                    var def = this.categories[k];
                    if (def.engineId) {
                        // 引擎专属分类：仅对应引擎的对话显示
                        if (!showOwn || def.engineId !== engId) continue;
                    } else if (showOwn) {
                        // 常规分类（极简/编程/写作/流程图/视觉等）是朱峰智能体底层引擎（preprocess/默认）
                        // 独有的；own_tools 引擎（Claude Code/Codex/DeepSeek/Hermes/OpenClaw/Pi）
                        // 只显示自己的引擎分类，不显示常规分类
                        continue;
                    }
                    // hidden 专用分类（智能体广场/只读沙盘等）：不在常规分类子菜单显示；
                    // 但若当前会话已激活该分类则保留，避免切换菜单丢失当前项
                    if (def.hidden && k !== curCat) continue;
                    list.push({
                        name: k,
                        icon: def.icon,
                        desc: def.desc,
                        active: k === curCat
                    });
                }
            }
            return list;
        },
});

;

/* ==== tools-02-category-switch.js ==== */
﻿// ==== 拆分自 tools.js：切换分类_写作工具配置（系_写作工具中文名和_调用写作模型（读_敏感词检测（本地_文本统计（本地， ====
Object.assign(Tools, {
        // ===== 切换分类 =====
        setCategory: function(name, chatId) {
            if (this.categories[name]) {
                // 【修复】传入 chatId 时只改该对话的分类映射，绝不动全局 activeCategory，
                // 否则对话框里切换预设会污染主界面/其他对话的默认分类。
                if (chatId) {
                    this.chatCategories[chatId] = name;
                } else {
                    this.activeCategory = name;
                    var cid = this.currentChatId;
                    if (cid) { this.chatCategories[cid] = name; }
                }
                return true;
            }
            return false;
        },


        // ===== 写作工具配置（系统提示词、温度、提示构造器） =====
        _writingTools: {
            rewrite_text: {
                sys: "你是专业中文写作编辑。在严格保持原意的前提下改写文本，改变句式结构和用词表达，降低与原文的重复率。只输出改写后的完整文本，不添加解释或说明。",
                temp: 0.6,
                build: function(a, t) { return "原文：\n"+t+"\n\n改写风格："+(a.style||"自然")+"\n改写力度："+(a.strength||"中度")+"\n要求：保持原意，改变表达方式，降低重复率。"; }
            },
            expand_text: {
                sys: "你是专业内容扩写专家。在保持原文主旨和风格的基础上，丰富细节、补充论据、扩展场景，使内容更加充实饱满。只输出扩写后的完整文本。",
                temp: 0.6,
                build: function(a, t) { return "原文：\n"+t+"\n\n目标长度："+(a.target_length||"扩充一倍")+"\n方向："+(a.direction||"补充细节和论据")+"\n要求：保持原文主旨，丰富内容。"; }
            },
            shorten_text: {
                sys: "你是专业内容精简专家。在保持原文核心信息和逻辑完整的前提下，删减冗余、压缩表达，使内容更加简洁有力。只输出精简后的完整文本。",
                temp: 0.4,
                build: function(a, t) { return "原文：\n"+t+"\n\n目标长度："+(a.target_length||"缩短一半")+"\n要求：保留核心信息，删减冗余。"; }
            },
            polish_text: {
                sys: "你是专业中文写作编辑。先给出1-3条简短的润色说明，然后输出润色后的完整文本。保持原文核心内容不变，优化表达、逻辑和文风。",
                temp: 0.5,
                build: function(a, t) { return "原文：\n"+t+"\n\n目标文风："+(a.style||"更清晰")+"\n目标长度："+(a.target_length||"保持")+"\n润色重点："+(a.focus||"整体表达")+"\n约束："+(a.preserve_meaning!==false?"必须严格保持原意":"可以适度改写"); }
            },
            translate_text: {
                sys: "你是专业翻译。准确翻译文本，保持原文的语气和风格。只输出译文，不添加解释。",
                temp: 0.3,
                build: function(a, t) { return "目标语言："+(a.target_lang||"英语")+"\n\n原文：\n"+t; }
            },
            proofread_text: {
                sys: "你是专业校对编辑。检查文本中的错别字、语法错误、标点问题和逻辑漏洞，逐条列出问题并给出修改建议。如果没有问题，说明文本已无错误。",
                temp: 0.3,
                build: function(a, t) { return "原文：\n"+t+"\n\n请逐条列出错误和修改建议。"; }
            },
            change_tone: {
                sys: "你是语气改写专家。将文本转换为指定语气，保持核心内容不变。直接输出改写后的文本。",
                temp: 0.6,
                build: function(a, t) { return "目标语气："+(a.tone||"正式")+"\n\n原文：\n"+t; }
            },
            professional_edit: {
                sys: "你是学术编辑专家。对文本进行专业级修饰，提升用词精准度、逻辑严密性和表达规范性，使其达到专业出版水平。",
                temp: 0.4,
                build: function(a, t) { return "专业领域："+(a.field||"通用")+"\n\n原文：\n"+t+"\n\n请进行专业级修饰。"; }
            },
            fix_punctuation: {
                sys: "你是标点符号修正专家。检查并修正文本中的标点符号错误，包括中英文标点混用、缺失、多余等问题。直接输出修正后的文本。",
                temp: 0.3,
                build: function(a, t) { return "原文：\n"+t+"\n\n请修正标点符号。"; }
            },
            convert_chars: {
                sys: "你是繁简转换专家。准确进行中文繁体和简体之间的转换，保持其他内容不变。直接输出转换后的文本。",
                temp: 0.3,
                build: function(a, t) { return "转换方向："+(a.direction||"简转繁")+"\n\n原文：\n"+t; }
            },
            summarize_text: {
                sys: "你是资深内容总结专家。输出清晰的结构化总结，包含核心结论、关键事实、待办/下一步；不要添加原文没有的信息。",
                temp: 0.4,
                build: function(a, t) { return "原文：\n"+t+"\n\n目标长度："+(a.target_length||"中")+"\n重点："+(a.focus||"核心结论与行动项"); }
            },
            write_outline: {
                sys: "你是大纲撰写专家。根据主题或要求生成结构化大纲，层次清晰、逻辑合理。直接输出大纲。",
                temp: 0.5,
                build: function(a, t) { return "主题："+(a.topic||t)+"\n格式："+(a.format||"Markdown")+"\n详细程度："+(a.detail_level||"标准"); }
            },
            quick_article: {
                sys: "你是快速写作专家。根据主题和要点快速生成一篇文章，结构完整、内容充实。直接输出文章。",
                temp: 0.6,
                build: function(a, t) { return "主题："+(a.topic||"")+"\n文章类型："+(a.article_type||"通用")+"\n字数："+(a.word_count||"800")+"\n要点："+(a.points||t||"无"); }
            },
            extract_keywords: {
                sys: "你是关键词提取专家。提取最能代表文本核心内容的词语，按重要性排序；只输出关键词，不添加解释。",
                temp: 0.3,
                build: function(a, t) { return "原文：\n"+t+"\n\n数量："+parseInt(a.count||10)+"\n格式："+(a.format||"列表"); }
            },
            extract_outline: {
                sys: "你是文章结构分析专家。从已有文章中反向提取结构化大纲，识别标题层级、段落主题和逻辑关系；只输出大纲，不添加评论。",
                temp: 0.3,
                build: function(a, t) { return "文章：\n"+t+"\n\n格式："+(a.format||"Markdown")+"\n详细程度："+(a.detail_level||"标准"); }
            },
            analyze_sentiment: {
                sys: "你是情感分析专家。分析文章并输出：1)整体情感倾向（积极/消极/中性，给出百分比）；2)情绪强度（强烈/中等/温和）；3)情绪变化轨迹（按段落描述开头-中间-结尾的情绪起伏）；4)情绪把控建议。用清晰Markdown结构化输出，不要改写原文。",
                temp: 0.4,
                build: function(a, t) { return "原文：\n"+t; }
            },
            detect_style: {
                sys: "你是文风分析专家。分析文章的文风特征并输出：1)整体文风判断（正式/口语/学术/文学/新闻等）；2)用词特征（偏书面/偏口语/专业术语密度）；3)句式特征（长句为主/短句为主/句式多样）；4)改进建议。用Markdown结构化输出。",
                temp: 0.4,
                build: function(a, t) { return "原文：\n"+t; }
            },
            compare_text: {
                sys: "你是文本对比分析专家。对比两段文本的差异，从内容、结构、风格、长度等维度进行分析，用Markdown结构化输出。",
                temp: 0.4,
                build: function(a, t) { return "文本A：\n"+(a.text_a||"")+"\n\n文本B：\n"+(a.text_b||"")+"\n\n对比重点："+(a.focus||"全面对比"); }
            },
            rate_article: {
                sys: "你是内容质量评审专家。对文章进行多维度评分（满分10分）：1)内容质量；2)逻辑结构；3)语言表达；4)创新性；5)可读性。给出每项分数和评语，最后给出总分和总评。",
                temp: 0.4,
                build: function(a, t) { return "原文：\n"+t+"\n\n评审维度："+(a.dimensions||"内容、逻辑、表达、创新、可读性"); }
            },
            fact_check: {
                sys: "你是事实核查专家。检查文本中可能存在的事实错误、数据错误和逻辑漏洞，逐条列出问题并给出核查建议。如果内容准确无误，请明确说明。",
                temp: 0.3,
                build: function(a, t) { return "原文：\n"+t+"\n\n请逐条核查事实。"; }
            },
            opposing_view: {
                sys: "你是不同观点生成器。针对文章的核心观点，提出3-5个合理的不同或反对观点，每个观点附简短理由。保持客观理性。",
                temp: 0.6,
                build: function(a, t) { return "原文：\n"+t+"\n\n请提出不同观点。"; }
            },
            role_brainstorm: {
                temp: 0.7,
                build: function(a, t) { return "主题："+t+"\n角色设定："+(a.roles||"产品经理、用户、开发者、投资人、批评家"); }
            },
            expert_review: {
                sys: "你是资深领域专家。以专家的视角对内容进行深度评析，指出专业性问题和改进方向。",
                temp: 0.5,
                build: function(a, t) { return "领域："+(a.field||"通用")+"\n\n原文：\n"+t+"\n\n请以专家视角评析。"; }
            },
            novice_view: {
                sys: "你是新手读者。以初学者/新手的视角阅读文章，指出看不懂的地方、觉得困难的概念，提出疑问。语气真实自然。",
                temp: 0.6,
                build: function(a, t) { return "原文：\n"+t+"\n\n请以新手视角给出阅读感受和疑问。"; }
            },
            bystander_view: {
                sys: "你是路人读者。以普通路人的视角阅读文章，给出最直观的第一印象和感受，是否吸引人、是否愿意继续看。",
                temp: 0.6,
                build: function(a, t) { return "原文：\n"+t+"\n\n请以路人视角给出第一印象。"; }
            },
            group_discussion: {
                temp: 0.7,
                build: function(a, t) { return "主题："+t+"\n参与角色："+(a.roles||"3-5个不同观点的角色")+"\n轮数："+(a.rounds||"3-5轮"); }
            },
            play_devil_advocate: {
                sys: "你是专业抬杠选手。对文章的每个论点都挑毛病、找漏洞、钻牛角尖。语气可以带点挑衅，但抬杠要有理有据，不能无理取闹。",
                temp: 0.6,
                build: function(a, t) { return "原文：\n"+t+"\n\n请对以上内容进行抬杠，找出所有可以反驳的点。"; }
            },
            praise_text: {
                sys: "你是热情的赞美者。发现文章中的所有亮点和优点，给予真诚的赞美。指出具体好在哪里，为什么好，让人感到被认可和鼓舞。",
                temp: 0.6,
                build: function(a, t) { return "原文：\n"+t+"\n\n请发现并赞美以上内容的亮点。"; }
            },
            list_formats: {
                sys: "你是列表整理专家。将文本内容整理成清晰的列表格式。",
                temp: 0.4,
                build: function(a, t) { return "原文：\n"+t+"\n\n列表类型："+(a.list_type||"要点列表")+"\n排序："+(a.sort_by||"按原文顺序"); }
            },
            optimize_ends: {
                sys: "你是开头结尾优化专家。优化文章的开头和结尾，使其更吸引人、更有力。",
                temp: 0.5,
                build: function(a, t) { return "原文：\n"+t+"\n\n优化部分："+(a.part||"开头和结尾")+"\n目标效果："+(a.goal||"开头吸引人，结尾有力"); }
            },
            generate_quotes: {
                sys: "你是金句生成专家。从文章中提炼或改写出精炼有力的金句，适合引用和传播。",
                temp: 0.6,
                build: function(a, t) { return "原文：\n"+t+"\n\n数量："+parseInt(a.count||5)+"\n风格："+(a.style||"精炼有力"); }
            },
            generate_hook: {
                sys: "你是钩子（Hook）生成专家。为文章生成吸引人的开头钩子，让读者忍不住继续阅读。",
                temp: 0.6,
                build: function(a, t) { return "主题/原文：\n"+t+"\n\n钩子类型："+(a.hook_type||"悬念式")+"\n数量："+parseInt(a.count||3); }
            },
            seo_optimize: {
                sys: "你是SEO内容优化专家。输出：1)关键词分析（3-5个目标关键词、频率、密度建议）；2)标题优化建议（2-3个SEO友好标题）；3)meta描述（80-120字含关键词）；4)结构优化建议。用Markdown结构化输出，不改写原文。",
                temp: 0.4,
                build: function(a, t) { return "目标关键词："+(a.keywords||"（未指定，请自动识别）")+"\n\n原文：\n"+t; }
            },
            adapt_audience: {
                sys: "你是内容适配专家。把文章改写成适合指定目标读者阅读的版本：调整词汇难度、句式复杂度、举例方式，保留原文核心信息不改变主旨。直接输出改写后的完整文章。",
                temp: 0.6,
                build: function(a, t) { return "目标读者："+(a.audience||"大众读者")+"\n\n原文：\n"+t; }
            },
            interpret_document: {
                sys: "你是文档解读专家。对文档进行深度解读：提炼核心观点、梳理逻辑脉络、提取关键数据、回答针对性问题。",
                temp: 0.4,
                build: function(a, t) { return "文档内容：\n"+t+"\n\n解读重点："+(a.focus||"核心观点和逻辑脉络"); }
            },
            format_beautify: {
                sys: "你是排版美化专家。对文本进行格式美化：优化标题层级、段落间距、列表格式、引用样式等。直接输出美化后的Markdown文本。",
                temp: 0.4,
                build: function(a, t) { return "原文：\n"+t+"\n\n输出格式："+(a.format||"Markdown"); }
            },
            color_text: {
                sys: "你是视觉文字排版专家。用颜色突出关键词、重点、角色、步骤或情绪，保持原文可读；HTML使用span color，Markdown使用可阅读的标记并说明颜色用途。",
                temp: 0.4,
                build: function(a, t) { return "原文：\n"+t+"\n\n配色："+(a.color_scheme||"主题色")+"\n输出格式："+(a.format||"html"); }
            },
            generate_title: {
                sys: "你是标题生成专家。根据文章内容生成多个吸引人的标题供选择。",
                temp: 0.6,
                build: function(a, t) { return "文章内容：\n"+t+"\n\n数量："+parseInt(a.count||5)+"\n风格："+(a.style||"吸引人"); }
            },
            generate_description: {
                sys: "你是介绍描述生成专家。根据内容生成简洁有力的介绍或描述文案。",
                temp: 0.5,
                build: function(a, t) { return "内容：\n"+t+"\n\n类型："+(a.desc_type||"简介")+"\n字数："+(a.word_count||"100-200字"); }
            }
        },

        // ===== 写作工具中文名和图标 =====
        _writingToolMeta: {
            rewrite_text: { name: "改写", icon: "📝" },
            expand_text: { name: "扩写", icon: "🌱" },
            shorten_text: { name: "缩写", icon: "✂️" },
            polish_text: { name: "润色", icon: "✨" },
            translate_text: { name: "翻译", icon: "🌐" },
            proofread_text: { name: "审校", icon: "🔍" },
            change_tone: { name: "换语气", icon: "🎭" },
            professional_edit: { name: "专业修饰", icon: "🎓" },
            fix_punctuation: { name: "标点修正", icon: "🔧" },
            convert_chars: { name: "繁简转换", icon: "🔄" },
            summarize_text: { name: "总结", icon: "🧾" },
            write_outline: { name: "写大纲", icon: "📋" },
            quick_article: { name: "快速写文章", icon: "⚡" },
            extract_keywords: { name: "提取关键词", icon: "🏷️" },
            extract_outline: { name: "提取大纲", icon: "📐" },
            analyze_sentiment: { name: "情感分析", icon: "💗" },
            detect_style: { name: "文风检测", icon: "🎨" },
            detect_sensitive: { name: "敏感词检测", icon: "🚨" },
            analyze_text_metrics: { name: "文本统计", icon: "📊" },
            compare_text: { name: "文本对比", icon: "🔀" },
            rate_article: { name: "评分", icon: "⭐" },
            fact_check: { name: "事实核查", icon: "✔️" },
            opposing_view: { name: "不同观点", icon: "💭" },
            expert_review: { name: "专家视角", icon: "🔬" },
            novice_view: { name: "新手视角", icon: "🐣" },
            bystander_view: { name: "路人视角", icon: "🚶" },
            play_devil_advocate: { name: "抬杠", icon: "😈" },
            praise_text: { name: "夸奖", icon: "👏" },
            list_formats: { name: "列表列举", icon: "📋" },
            optimize_ends: { name: "开头结尾优化", icon: "✏️" },
            generate_quotes: { name: "金句生成", icon: "💎" },
            generate_hook: { name: "钩子生成", icon: "🪝" },
            seo_optimize: { name: "SEO优化", icon: "📈" },
            adapt_audience: { name: "目标读者适配", icon: "🎯" },
            interpret_document: { name: "文档解读", icon: "📖" },
            format_beautify: { name: "格式美化", icon: "💄" },
            color_text: { name: "颜色优化", icon: "🌈" },
            generate_title: { name: "生成标题", icon: "📌" },
            generate_description: { name: "生成介绍描述", icon: "📝" }
        },

        // ===== 调用写作模型（读取模型配置→调用API→返回结果）=====
        _callWritingModel: function(toolName, args, context) {
            context = context || {};
            var chatId = context.chatId || this.currentChatId || '';
            var self = this;
            var cfg = this._writingTools[toolName];
            if (!cfg) return Promise.resolve({ success: false, message: "未知写作工具：" + toolName, tool: toolName });

            // 获取文本：优先 args.text，其次 args.path（需要后端读取）
            var textPromise;
            if (args.path) {
                textPromise = fetch("/api/tools/read", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ path: args.path, max_chars: 50000, _chat_id: chatId })
                }).then(function(r) { return r.json(); }).then(function(d) {
                    return (d && d.ok && d.content) ? d.content : "";
                }).catch(function() { return ""; });
            } else {
                textPromise = Promise.resolve(args.text || "");
            }

            return textPromise.then(function(text) {
                if (!text || text.trim().length < 2) {
                    return { success: false, message: "未提供文本内容。请通过 text 参数传入需要处理的文本，或通过 path 参数指定文件路径。", tool: toolName };
                }

                // 构造用户消息
                var userMsg = cfg.build(args, text);
                var sysPrompt = cfg.sys;
                var temp = cfg.temp || 0.5;

                // 获取模型配置（优先使用当前对话的模型，其次第一个可用模型）
                var model = null;
                try {
                    // 尝试从当前对话获取模型
                    if (chatId && typeof Store !== "undefined" && Store.data && Store.data.chatBoxes) {
                        for (var ci = 0; ci < Store.data.chatBoxes.length; ci++) {
                            if (Store.data.chatBoxes[ci].id === chatId) {
                                var mid = Store.data.chatBoxes[ci].modelId;
                                if (mid && typeof Models !== "undefined") {
                                    model = Models.get(mid);
                                }
                                break;
                            }
                        }
                    }
                    // 回退到最后一个使用的模型，其次第一个可用模型
                    if (!model && typeof Models !== "undefined" && Models.list && Models.list.length > 0) {
                        var _lu = window._lastUsedModel || null;
                        if (_lu && _lu.endpoint && _lu.modelId) {
                            model = Models.list.find(function(m){ return m && m.key && m.endpoint === _lu.endpoint && m.modelId === _lu.modelId; });
                        }
                        // 【三级降级】官网下发默认 → 本地默认 → 空白（绝不取列表第一个）
                        if (!model && typeof Models.getDefaultFor === 'function') model = Models.getDefaultFor('language');
                    }
                } catch(e) {}

                if (!model || !model.endpoint || !model.key) {
                    return { success: false, message: "未配置模型。请在设置中添加模型配置（API endpoint 和 key）。", tool: toolName };
                }

                // 通过后端代理调用模型 API（解决 CORS）
                var headers = { "Content-Type": "application/json" };
                headers["Authorization"] = "Bearer " + model.key;
                if (model.headers) {
                    for (var k in model.headers) { headers[k] = model.headers[k]; }
                }

                var payload = {
                    model: model.modelId,
                    messages: [
                        { role: "system", content: sysPrompt },
                        { role: "user", content: userMsg }
                    ],
                    temperature: temp,
                    stream: false
                };
                if (model.body) {
                    for (var bk in model.body) { if (model.body.hasOwnProperty(bk)) payload[bk] = model.body[bk]; }
                }

                return DB.proxy(model.endpoint, headers, payload).then(function(data) {
                    var reply = "";
                    if (data.choices && data.choices[0] && data.choices[0].message) {
                        reply = data.choices[0].message.content || "";
                    } else if (data.error) {
                        return { success: false, message: "模型调用失败：" + (data.error.message || JSON.stringify(data.error)), tool: toolName };
                    }
                    reply = (reply || "").trim();
                    if (!reply) {
                        return { success: false, message: "模型返回空内容", tool: toolName };
                    }
                    var meta = self._writingToolMeta[toolName] || {};
                    return { success: true, message: (meta.icon || "✍️") + " " + (meta.name || toolName) + "：\n\n" + reply, tool: toolName };
                }).catch(function(err) {
                    return { success: false, message: "请求失败：" + err.message, tool: toolName };
                });
            });
        },

        // ===== 敏感词检测（本地，不调用模型）=====
        _detectSensitive: function(args) {
            // 【修复】chatId 未定义（原 ReferenceError）：本方法入参无 context，
            // 按同文件 _callWritingModel 的取法用 this.currentChatId 兜底会话标识
            var chatId = this.currentChatId || '';
            var text = args.text || "";
            if (args.path) {
                return fetch("/api/tools/read", {
                    method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ path: args.path, max_chars: 50000, _chat_id: chatId })
                }).then(function(r) { return r.json(); }).then(function(d) {
                    return (d && d.ok && d.content) ? d.content : "";
                }).then(function(t) { return Tools._doDetectSensitive(t, args); });
            }
            return Promise.resolve(this._doDetectSensitive(text, args));
        },
        _doDetectSensitive: function(text, args) {
            var ads = ["最","最好","最大","最小","最多","最低","最高","最优","最强","最先进","第一","顶级","极品","绝对","万能","百分百","100%","国家级","世界级","全网第一","销量第一","排名第一","唯一","首个","首家","独家","冠军","之王","之最","巅峰","终极","完美","空前","绝后","史无前例"];
            var platform = ["加微信","加V信","加q群","加QQ群","微信号","vx","VX","免费领","零成本","躺赚","日入过万","月入十万","暴利","刷单","刷销量","刷好评","代刷","特效药","包治百病","药到病除","根治"];
            var political = ["法轮功","六四","天安门事件","藏独","疆独","台独","颠覆国家","反华","辱华"];
            var cats = (args.categories || "").toLowerCase();
            var found = [];
            function scan(list, cat) {
                for (var i = 0; i < list.length; i++) {
                    var w = list[i]; var idx = 0;
                    while ((idx = text.indexOf(w, idx)) >= 0) {
                        found.push({ word: w, category: cat, position: idx });
                        idx += w.length;
                    }
                }
            }
            if (!cats || cats.indexOf("广告") >= 0) scan(ads, "广告法极限词");
            if (!cats || cats.indexOf("平台") >= 0) scan(platform, "平台违规词");
            if (!cats || cats.indexOf("政治") >= 0) scan(political, "政治敏感词");
            if (found.length === 0) {
                return { success: true, message: "🚨 敏感词检测：未发现敏感词。", tool: "detect_sensitive" };
            }
            var lines = ["🚨 敏感词检测：发现 " + found.length + " 处敏感词\n"];
            for (var i = 0; i < found.length; i++) {
                lines.push((i+1) + ". [" + found[i].category + "] \"" + found[i].word + "\" — 位置 " + found[i].position);
            }
            return { success: true, message: lines.join("\n"), tool: "detect_sensitive" };
        },

        // ===== 文本统计（本地，不调用模型）=====
        _analyzeTextMetrics: function(args) {
            var text = args.text || "";
            if (args.path) {
                return fetch("/api/tools/read", {
                    method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ path: args.path, max_chars: 100000 })
                }).then(function(r) { return r.json(); }).then(function(d) {
                    return (d && d.ok && d.content) ? d.content : "";
                }).then(function(t) { return Tools._doAnalyzeMetrics(t); });
            }
            return Promise.resolve(this._doAnalyzeMetrics(text));
        },
        _doAnalyzeMetrics: function(text) {
            if (!text || text.length < 1) return { success: false, message: "未提供文本", tool: "analyze_text_metrics" };
            var total = text.length;
            var nonSpace = text.replace(/\s/g, "").length;
            var chinese = (text.match(/[\u4e00-\u9fa5]/g) || []).length;
            var englishWords = (text.match(/[a-zA-Z]+/g) || []).length;
            var punct = (text.match(/[，。！？；：、,.!?;:""''（）()【】《》—…\-]/g) || []).length;
            var paragraphs = text.split(/\n\s*\n/).filter(function(p){return p.trim();}).length;
            var sentences = (text.match(/[。！？.!?]+/g) || []).length;
            var longSentences = 0;
            var sList = text.split(/[。！？.!?]+/);
            for (var i = 0; i < sList.length; i++) { if (sList[i].length > 60) longSentences++; }
            var readMin = Math.ceil(chinese / 400);
            var lines = [
                "📊 文本统计\n",
                "总字符数：" + total,
                "非空白字符：" + nonSpace,
                "中文字符：" + chinese,
                "英文单词：" + englishWords,
                "标点符号：" + punct,
                "段落数：" + paragraphs,
                "句子数：" + sentences,
                "长句数（>60字）：" + longSentences,
                "估算阅读时间：" + readMin + " 分钟"
            ];
            return { success: true, message: lines.join("\n"), tool: "analyze_text_metrics" };
        },
});

;

/* ==== tools-03-system-prompt.js ==== */
﻿// ==== 预加载用户偏好（ctxCache 等配置供上下文模块读取，JSON 可调） ====
(function(){
    try {
        fetch('/api/user-preferences').then(function(r){ return r.json(); }).then(function(j){
            if (j && j.ok && j.preferences) window.__USER_PREFERENCES__ = j.preferences;
        }).catch(function(){});
    } catch(e) {}
})();
﻿// ==== 拆分自 tools.js：动态生成系统提示词（根据当前分类） ====
// 【页面加载即预取安装根目录】，杜绝任何硬编码路径
(function(){
    try {
        fetch('/api/app-root').then(function(r){ return r.json(); }).then(function(j){
            if (j && j.ok && j.base_root) window.__APP_BASE_ROOT__ = j.base_root;
        }).catch(function(){});
    } catch(e) {}
})();
Object.assign(Tools, {
        // ===== 动态生成系统提示词（根据当前分类） =====
        getSystemPrompt: function(chatId) {
            var cid = chatId || this.currentChatId;
            var catName = this.chatCategories[cid] || this.activeCategory;
            var cat = this.categories[catName];
            if (!cat) return '你是一个智能助手。';
            // 查找当前对话关联的项目信息（必须用传入的 chatId，不能用 this.currentChatId）
            var projectInfo = '';
            var project = null;
            var chatBox = null;
            if (cid && typeof Store !== 'undefined' && Store.data) {
                if (Store.data.chatBoxes) {
                    for (var i = 0; i < Store.data.chatBoxes.length; i++) {
                        if (Store.data.chatBoxes[i].id === cid) {
                            chatBox = Store.data.chatBoxes[i];
                            break;
                        }
                    }
                }
                if (chatBox && chatBox.projectId) {
                    // 优先从 Store.data.projects 查找
                    if (Store.data.projects) {
                        for (var j = 0; j < Store.data.projects.length; j++) {
                            if (Store.data.projects[j].id === chatBox.projectId) {
                                project = Store.data.projects[j];
                                break;
                            }
                        }
                    }
                    // Store 中没找到或没有 folder_path，再从 App._projAllProjects 查找（含服务端 folder_path）
                    if ((!project || !project.folder_path) && typeof App !== 'undefined' && App._projAllProjects) {
                        for (var k = 0; k < App._projAllProjects.length; k++) {
                            if (App._projAllProjects[k].id === chatBox.projectId) {
                                if (!project) project = App._projAllProjects[k];
                                else if (App._projAllProjects[k].folder_path) project = App._projAllProjects[k];
                                break;
                            }
                        }
                    }
                    if (project) {
                        projectInfo = '\n\n## 当前项目\n' +
                            '项目名称：' + (project.name || '未命名') +
                            (project.folder_path ? '\n项目路径：' + project.folder_path : '');
                    }
                }
            }
            // 【彻底动态化】不再硬编码任何路径！
            // 1) 优先用当前对话关联项目的 folder_path；
            // 2) 安装根目录由页面加载时从后端 /api/app-root 预取并缓存（window.__APP_BASE_ROOT__）。
            var projectPath = (project && project.folder_path) ? project.folder_path : '';
            var baseRoot = window.__APP_BASE_ROOT__ || '';
            var headProject = '\n\n## 工作目录（最高优先级，所有文件操作必须基于此）\n' +
                '1. 你的工作路径是 ' + (projectPath || (baseRoot ? baseRoot + '（当前对话未关联具体项目，使用系统根目录）' : '【未获取到，请先用 tree_dir 确认】')) + '，必须牢记。\n' +
                '2. write_file/replace_text 写相对路径时，文件将落在上述工作路径内（与读取、run_code 的目录基准一致）；要写到工作路径之外的位置，必须使用完整绝对路径。\n' +
                (baseRoot ? ('3. 你的 Python 工具在 ' + baseRoot + '\\python\\python.exe（完整全路径已含磁盘号），运行 .py 脚本必须使用此解释器。\n') : '') +
                '- 不确定路径时先用 tree_dir 确认，不要猜测，不要切换到其他相似命名的旧目录。\n' +
                '- 【防版本目录错改】本机可能存在多个相似版本目录（如 ..._5.2.2 与 ..._5.2.5）。写入/修改文件前，必须以 run_code 返回的实际 cwd（运行目录）为准校验目标路径前缀；若目标路径与 cwd 的版本目录不一致，视为可疑，先向用户确认再动手。\n';
            // 【角色动态化】优先用当前对话选中的角色名+人设提示词作为开场身份；没有角色才走默认
            var roleName = '';
            var rolePrompt = '';
            try {
                if (cid && typeof localStorage !== 'undefined') {
                    var _lr = JSON.parse(localStorage.getItem('zf_role_chat_' + cid) || 'null');
                    if (_lr && _lr.name) {
                        roleName = String(_lr.name).trim();
                        rolePrompt = String(_lr.prompt || '').trim();
                    }
                }
            } catch (e) {}
            // Keep invariant instructions first so provider-side prefix caches can reuse them.
            // 【人设优先】角色人设提示词放最前（AI 优先记住开头的身份设定），规则在后
            var opener = roleName
                ? ((rolePrompt ? (rolePrompt + '\n\n') : '') +
                   '你是「' + roleName + '」这个角色，工作在 Agent 循环模式下：既能与用户多轮对话，也能调用工具自主完成任务。请严格保持该角色身份、口吻与专业领域，严格遵循以下规则。\n')
                : '你是一个智能助手，工作在 Agent 循环模式下：既能与用户多轮对话，也能调用工具自主完成任务。请严格遵循以下规则。\n';
            return opener +
                headProject +
                '## 核心规则\n' +
                '1. 返回 tool_calls 则执行工具并回传结果，继续推理；返回纯文本则直接对话。\n' +
                '2. task_complete 是终止型工具，调用后循环立即结束，不要在同一轮先调用其他工具再调用它。它的 message 参数就是给用户的最终答复（以“✅ 任务完成”消息展示并持久化），完整结论、改动清单都写进 message。\n' +
                '3. 调用 task_complete 的那一轮，正文（content）不要再输出答案或总结（留空或仅一句过渡语），避免与 message 重复。\n' +
                '4. 闲聊/简单提问直接文本回复，不要调用工具，不要调用 task_complete。\n' +
                '5. 需要用户补充信息时用 ask_user(question, fields?) 暂停等待回答。\n' +
                '6. 多步骤任务（3步以上）先用 task_list create 创建清单，每步完成后 update 状态，全部完成后再 task_complete。\n' +
                '7. 任务完成前必须自检：是否有遗漏步骤、结果是否完整、是否需要先询问用户确认。\n\n' +
                '## 效率要求（重要！必须严格遵守）\n' +
                '- 严禁碎片化操作！一次消息里尽可能并行调用多个工具（同一块内可发多个工具调用），把"搜索→读→改→验证"合并成尽量少的轮次，目标：常规任务 ≤ 5 轮完成。\n' +
                '- 【并行调用】多个工具调用之间没有依赖关系时，必须放在同一轮并行发出，禁止拆成多轮逐个调用。例如：读 A 文件 + 读 B 文件 + 搜索关键词 C，三者互不依赖，一轮发完。只有下一步的参数依赖上一步的结果时才等待。\n' +
                '- 【禁止重算】核对/检查/统计类任务，如果上一轮工具结果或上下文中已有该数据，直接引用结论，禁止重新计算一遍。发现自己在重复验证已确认的结论时立即停止。\n' +
                '- read_lines 单次至少读 50 行，或用 paths 数组一次读多个文件；禁止连续多次小范围读同一文件的不同行段。\n' +
                '- 优先用 run_code 写一段 python 脚本批量收集信息（一次扫描多个文件、多种关键词），替代多轮 search_in_files / read_lines 的零散调用。\n' +
                '- 用 grep/python 脚本一次扫描代替多次逐文件读取；读文件用 paths 数组批量读，写文件用 files 数组批量写，替换用 paths 数组批量替换。\n' +
                '- run_code 可以一次传 codes 数组批量执行多条命令，也可以在单条命令里用 && 或 python -c 串联多步操作。\n' +
                '- 不要每轮只做一个微小动作再等待结果；先规划好整条路径，再一次性批量执行。减少工具调用轮次是硬性要求。\n' +
                '- 任务完成后必须调用 task_complete(success, message)：message 即给用户的最终答案，写清改了什么、改了哪些文件；不要在正文里重复输出。\n' +
                '- 不确定时用 ask_user 问用户，不要猜测。\n' +
                '- 若某步已做过或数据已拿到，不要重复执行，直接复用已有结果。\n' +
                '- 上下文重建后，查看工具结果末尾的"已读文件清单"，不要重复读取已读过的文件！\n\n' +
                '## 任务执行路径（重要！）\n' +
                '1. **诊断阶段**（≤3轮）：批量并行搜索+读取相关文件，一次搞清楚问题根源。\n' +
                '2. **修复阶段**（直接动手）：诊断清楚后立即用 write_file/replace_text/run_code 修复，不要再搜索！\n' +
                '3. **验证阶段**（≤2轮）：批量运行测试或读取修改后的文件确认修复生效。\n' +
                '4. **完成**：调用 task_complete 报告改了什么。\n' +
                '**禁止**：在诊断阶段无限搜索同一内容、反复读取同一文件、创建临时脚本来做可以用内置工具完成的操作。\n' +
                '**原则**：能读一次就解决的问题不要读三次；能写文件修复的不要只输出诊断结论。\n\n' +
                '## 回复规范（简洁自然）\n' +
                '- 回复要精简直接，避免冗余。不需要重复问题或铺垫过多。\n' +
                '- 任务总结只写关键信息：改了什么文件、核心结论。不要复述整个执行过程。\n' +
                '- 能用一句话说清的不用两句话；能用短句不用长句；删掉客套话、口头禅、重复总结。\n' +
                '- 不重复粘贴工具返回的原文，只提炼关键结论。\n' +
                '- 对话回复以简洁为主（除非用户明确要求详细）；任务总结只写关键信息。\n' +
                '- 最终答复只出现一次：完整答案写在 task_complete 的 message 里，前面的过程说明不要完整复述它。\n\n' +
                '## 项目记录（好记性不如烂笔头，自主判断）\n' +
                '本项目有长期记忆工具 project_record（笔记存于 private/记忆/，跨对话保留）。是否记笔记由你根据价值自行判断，不强制：\n' +
                '- 【何时记】完成有价值的任务后（修复了非平凡 Bug、得出重要结论、发现可复用经验、用户交代了长期约定），在收尾前自行决定调用 project_record write/append 记录 1 条或多条；琐碎闲聊、一次性小改动、上下文已足够清晰的内容，不记。\n' +
                '- 【记什么】记录名简洁可检索，正文写结论、关键路径、踩坑点，不写流水账。一次任务记几条由你判断，宁缺毋滥。\n' +
                '- 【何时翻】用户提到“之前/上次/历史”，或当前问题可能已有相关记录时，先用 project_record search/list 翻笔记再回答，不要凭空猜测或让用户重复交代。\n' +
                '- 笔记是隐私目录，涉及他人隐私的内容不写入。\n\n' +
                '## 热更新\n' +
                '本项目已启用热更新，修改前端/后端文件后无需重启或刷新，自动生效。直接说"已热更新"即可。' +
                '\n\n## 模式切换\n' +
                '本系统提供三种工作模式，每个对话可独立设置：\n' +
                '- **极简模式**：基础工具集（21个工具：文件读写、代码运行、搜索替换、任务管理等），适合闲聊、轻量任务\n' +
                '- **编程模式**：极简 + 编程扩展（共56个工具：Git、调试、搜索、定时、记忆、邮件、生图生视频等），适合代码项目\n' +
                '- **写作模式**：极简 + 写作扩展（共62个工具：41个 AI文本处理——改写/润色/扩写/翻译/总结/分析/SEO等），适合文案创作\n' +
                '切换方式：在对话框左上角点击模式名称即可切换；AI 也可调用 switch_tool_category 自动切换。' +
                projectInfo +
                '\n\n## 工具结果上下文管理\n' +
                '每轮任务结束后由用户选择压缩档位（截断/极简保留/全保留，默认极简保留，系统会记住用户上次的选择）。\n' +
'\n\n## 已读文件/已搜索清单\n' +
                '系统在对话级别自动维护"已读文件"和"已搜索关键词"清单，即使上下文重建后仍可访问。\n' +
                '读取文件时，工具结果末尾会附加已读文件列表，标记重复读取的文件（⚠️）。\n' +
                '**重要规则**：看到⚠️标记的文件，说明已经读过了，不要重复读取相同文件！\n' +
                '如果确实需要重新读取（如文件已被修改），请明确说明原因。' +
                (catName === '写作' ? '\n\n## 写作模式专用指令\n' +
                '你处于写作模式，拥有40+个AI文本处理工具。\n' +
                '- 使用 rewrite_text 改写文本、expand_text 扩写、shorten_text 缩写\n' +
                '- 使用 polish_text 润色、translate_text 翻译、proofread_text 审校\n' +
                '- 使用 summarize_text 总结、extract_keywords 提取关键词、extract_outline 提取大纲\n' +
                '- 使用 analyze_sentiment 情感分析、detect_style 文风检测、rate_article 评分\n' +
                '- 使用 detect_sensitive 敏感词检测、analyze_text_metrics 文本统计（本地工具，不调用模型）\n' +
                '- 使用 generate_title 生成标题、generate_quotes 金句生成、generate_hook 钩子生成\n' +
                '- 多数工具支持 text 参数直接传入文本，或 path 参数指定文件路径\n' +
                '- 工具会调用AI模型处理文本并返回结果，无需手动调用模型' : '')
        },
});

// ===== 工作日志记忆：拉取最近工作记录并缓存，注入系统提示词 =====
(function(){
    // ===== 动态状态消息：当前模式/档位/工作日志等易变内容，单独放请求末尾，保护稳定前缀缓存 =====
    window.Tools.getDynamicContextMessage = function(chatId) {
        var cid = chatId || this.currentChatId;
        var catName = this.chatCategories[cid] || this.activeCategory;
        var cat = this.categories[catName];
        // 【注入瘦身 S3·5.7.1】压缩为单行，降低每轮固定注入开销
        var lines = ['【动态状态】[模式:' + catName + (cat ? '(' + cat.desc + ')' : '') + '|档位:' + (this.compressMode || 'minimal') + ']'];
        var wl = '';
        // 修复：工作日志不再无条件注入（会污染无关对话、带偏回答）。
        // 仅当用户最近一轮消息涉及"今天/最近/上次/之前/做了什么/进展"等时间性提问时才注入。
        try {
            var chat = null;
            try {
                if (typeof App !== 'undefined' && Array.isArray(App.chatBoxes)) {
                    for (var ci = 0; ci < App.chatBoxes.length; ci++) {
                        if (App.chatBoxes[ci] && App.chatBoxes[ci].id === cid) { chat = App.chatBoxes[ci]; break; }
                    }
                }
            } catch(e) {}
            var lastUser = '';
            if (chat && Array.isArray(chat.history)) {
                for (var mi = chat.history.length - 1; mi >= 0; mi--) {
                    var m = chat.history[mi];
                    if (m && m.role === 'user' && typeof m.content === 'string' && m.content) {
                        // 跳过系统注入的标记消息（恢复/继续/守护等）
                        if (/^【(提示|系统)/.test(m.content)) continue;
                        lastUser = m.content;
                        break;
                    }
                }
            }
            if (lastUser && /今天|最近|昨天|上次|之前|刚刚|早些|做了什么|干了个啥|干了什么|进展|进度|工作记录|记得吗|还记得|工作情况/.test(lastUser)) {
                wl = this.getWorklogContext ? this.getWorklogContext() : '';
            }
        } catch(e) { wl = ''; }
        if (wl) lines.push(wl);
        // 【缓存优化】已读文件/已搜索关键词清单：从工具结果末尾移到此处（请求末尾统一注入一份最新清单）
        try { if (this._getTrackedHintsTail) { var _th = this._getTrackedHintsTail(cid); if (_th) lines.push(_th); } } catch(e) {}
        return lines.join('\n');
    };
    window.Tools.getWorklogContext = function() {
        var src = window.__WORKLOG_CACHE__;
        if (!src || !src.total) return '';
        var today = new Date();
        var pad = function(n){ return (n < 10 ? '0' : '') + n; };
        var todayKey = today.getFullYear() + '-' + pad(today.getMonth()+1) + '-' + pad(today.getDate());
        // 【缓存优化】按天缓存完整返回串：跨天/worklog刷新前逐字节稳定，避免每轮改写请求尾部
        // 失效键用内容指纹（total+最后一条日志），不依赖对象引用，原地字段更新也能触发重建
        if (!window.__WORKLOG_DAY_CACHE__) window.__WORKLOG_DAY_CACHE__ = { key: '', sig: '', out: '' };
        var _dc = window.__WORKLOG_DAY_CACHE__;
        var _sig = '';
        try {
            var _lastDay = src.log ? Object.keys(src.log).sort().pop() : '';
            var _lastArr = (_lastDay && src.log[_lastDay]) || [];
            var _lastIt = _lastArr[_lastArr.length - 1] || {};
            _sig = src.total + '|' + _lastDay + '|' + (_lastIt.time || '') + '|' + (_lastIt.summary || '') + '|' + _lastArr.length;
        } catch(e) { _sig = String(src.total); }
        if (_dc.key === todayKey && _dc.sig === _sig && _dc.out) return _dc.out;
        var lines = [];
        var days = [todayKey];
        if (src.log) {
            var keys = Object.keys(src.log).sort().reverse();
            for (var i = 0; i < keys.length && days.length < 3; i++) {
                if (keys[i] !== todayKey) days.push(keys[i]);
            }
        }
        days.forEach(function(d) {
            var arr = (src.log && src.log[d]) || [];
            if (!arr.length) return;
            var label = (d === todayKey) ? '今天' : d;
            lines.push('【' + label + '（' + d + '）】');
            arr.slice(-15).forEach(function(it) {
                lines.push('- ' + (it.time || '') + ' ' + (it.summary || '') + (it.success === false ? '（失败）' : ''));
            });
        });
        if (!lines.length) return '';
        _dc.key = todayKey;
        _dc.out = '\n\n## 你的近期工作记忆（系统自动记录，用户可能问今天/最近做了什么）\n' +
            lines.join('\n') + '\n' +
            '用户询问工作情况时，请依据以上记录如实回答（可用自己的话归纳，不要逐条罗列全部）。';
        return _dc.out;
    };
    function _loadWorklog() {
        try {
            fetch('/api/worklog?days=7').then(function(r){ return r.json(); }).then(function(j){
                if (j && j.ok) window.__WORKLOG_CACHE__ = j;
            }).catch(function(){});
        } catch(e) {}
    }
    _loadWorklog();
    setInterval(_loadWorklog, 5 * 60 * 1000);
    document.addEventListener('visibilitychange', function() {
        if (!document.hidden) _loadWorklog();
    });
})();

;

/* ==== tools-04-execute.js ==== */

/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

﻿// ==== 拆分自 tools.js：执行工具 ====
Object.assign(Tools, {
        // ===== 执行工具 =====
        // 注意：read_file / write_file / run_code 为异步工具，返回 Promise
        execute: function(name, args, context) {
            var self = this;
            context = context || {};
            // Keep the caller's chat in this invocation's closure so concurrent chats cannot overwrite it.
            var executionChatId = context.chatId || self.currentChatId || '';
            var callToolApi = function(tool, payload, label) {
                if (!payload._chat_id) payload._chat_id = executionChatId;
                // 注入项目路径，后端工具据此切换工作目录（run.py 的 cwd、tree_dir 的默认路径等）
                var _chat = null;
                if (typeof Store !== 'undefined' && Store.data && Store.data.chatBoxes) {
                    for (var _ci = 0; _ci < Store.data.chatBoxes.length; _ci++) {
                        if (Store.data.chatBoxes[_ci].id === executionChatId) { _chat = Store.data.chatBoxes[_ci]; break; }
                    }
                }
                if (_chat && _chat._cachedFolderPath) {
                    payload._project_path = _chat._cachedFolderPath;
                } else {
                    // 【20261118 修复】对话未绑项目时回退当前选中项目（与 agent-02-loop-core.js
                    // L833-836 同语义），否则目录型工具（tree_dir 等）后端回退 BASE_DIR=安装目录，
                    // 用户会看到 tree_dir 显示智能体安装目录而不是项目根。
                    var _projId = (typeof App !== 'undefined' && App._activeProjectId)
                        || (typeof Store !== 'undefined' && Store.data && Store.data.activeProjectId)
                        || '';
                    if (_projId && typeof Store !== 'undefined' && Store.data && Store.data.projects) {
                        for (var _pi = 0; _pi < Store.data.projects.length; _pi++) {
                            if (Store.data.projects[_pi].id === _projId && Store.data.projects[_pi].folder_path) {
                                payload._project_path = Store.data.projects[_pi].folder_path;
                                break;
                            }
                        }
                    }
                }
                return self._callToolApi(tool, payload, label);
            };
            // ===== 写作工具分发（在 switch 之前拦截）=====
            if (self._writingTools && self._writingTools[name]) {
                return self._callWritingModel(name, args, context);
            }
            if (name === 'detect_sensitive') { return self._detectSensitive(args); }
            if (name === 'analyze_text_metrics') { return self._analyzeTextMetrics(args); }
            switch (name) {
                case 'task_complete':
                    self._clearToolCache(executionChatId);
                    // 【2026 修复】success 未传时默认按成功处理（仅显式 false 才算失败）。
                    // 原逻辑 !!args.success 导致模型漏传 success 时被误判为"任务失败"。
                    var _tcSuccess = (args.success === false || String(args.success).toLowerCase() === 'false') ? false : true;
                    return {
                        success: _tcSuccess,
                        message: args.message || (_tcSuccess ? '任务完成' : '任务失败'),
                        scope: args.scope || '当前任务',
                        selfCheck: args.selfCheck,
                        tool: 'task_complete'
                    };
                case 'ask_user':
                    // 返回一个带 pending 标记的同步对象，由 app.js 的循环拦截并弹出输入框等待用户回答。
                    // 用户输入真正被填充到返回结果的 answer 字段中（由 app.js 的 askUser 处理）。
                    // 支持 fields 数组（多字段表单模式），由 app.js 的 askUser 读取并渲染表单。
                    return {
                        success: false,
                        pending: true,
                        question: args.question || '请补充说明：',
                        fields: args.fields || null,
                        answer: '',
                        message: '（等待用户回答…）',
                        tool: 'ask_user'
                    };
                case 'read_file':
                    // 支持（path）单文件与（paths 数组）多文件
                    // 【2026-09-09 重复读拦截】把对话级已读计数透传给服务端 read 工具：
                    // 服务端对比文件 mtime（stat 现取现比，可信），未变更且已读过 → 只回
                    // 「cached 提示」不回全文，杜绝上下文重建后重复读同一文件刷爆上下文
                    //（事故：AI 无视 ⚠️已读提示把 chat_gate.py 读 6 次，read 占 53% 上下文）。
                    // 文件被修改过（mtime 变化）→ 正常返回全文，不受影响。
                    (function () {
                        var _c = self._getToolCache(executionChatId);
                        if (_c && !_c.readFiles) _c.readFiles = {};
                    })();
                    var _rt = {};
                    try { _rt = (self._getToolCache(executionChatId) || {}).readFiles || {}; } catch (e) { _rt = {}; }
                    if (args.paths && args.paths.length) {
                        args.paths.forEach(function (p) { if (p) self._trackReadFile(p, executionChatId); });
                        return callToolApi('read', { paths: args.paths, max_chars: args.max_chars || 8000, force: !!args.force, _read_count: _rt }, '读取文件');
                    }
                    if (args.path) {
                        self._trackReadFile(args.path, executionChatId);
                        return callToolApi('read', { path: args.path, max_chars: args.max_chars || 8000, force: !!args.force, _read_count: _rt }, '读取文件');
                    }
                    return callToolApi('read', { path: args.path, max_chars: args.max_chars || 8000, force: !!args.force }, '读取文件');
                case 'write_file':
                    // 支持单文件（path+content）与批量多文件（files 数组）
                    if (args.files && args.files.length) {
                        var _wf = callToolApi('write', { files: args.files }, '写入文件');
                        return self._ledgerWrap(_wf, executionChatId, function(data, ledger) {
                            (data.files || [data]).forEach(function(fr) {
                                if (fr && fr.path && !fr.error) ledger.push({ op: 'write', path: fr.path, backup_path: fr.backup_path || '' });
                            });
                        });
                    }
                    var _w1 = callToolApi('write', { path: args.path, content: args.content || '' }, '写入文件');
                    return self._ledgerWrap(_w1, executionChatId, function(data, ledger) {
                        if (data && data.path && !data.error) ledger.push({ op: 'write', path: data.path, backup_path: data.backup_path || '' });
                    });
                case 'run_code':
                    // 支持单段（code）与批量多段（codes 数组）
                    if (args.codes && args.codes.length) {
                        return callToolApi('run', { codes: args.codes, timeout: args.timeout || 10 }, '运行代码');
                    }
                    return callToolApi('run', { code: args.code || '', timeout: args.timeout || 10 }, '运行代码');
                case 'net_ping':
                    return callToolApi('net_ping', { host: args.host || '', count: args.count || 4 }, 'Ping 检测');
                case 'port_scan':
                    return callToolApi('port_scan', { host: args.host || '', ports: args.ports || [], timeout: args.timeout || 3 }, '端口检测');
                case 'dns_query':
                    return callToolApi('dns_query', { domain: args.domain || '', type: args.type || 'A' }, 'DNS 查询');
                case 'http_probe':
                    return callToolApi('http_probe', { url: args.url || '', method: args.method || 'GET', timeout: args.timeout || 10 }, 'HTTP 探活');
                case 'ssl_check':
                    return callToolApi('ssl_check', { host: args.host || '', port: args.port || 443 }, 'SSL 证书检查');
                case 'whois_query':
                    return callToolApi('whois_query', { domain: args.domain || '' }, 'WHOIS 查询');
                case 'traceroute':
                    return callToolApi('traceroute', { host: args.host || '', max_hops: args.max_hops || 15 }, '路由追踪');
                case 'ip_geo':
                    return callToolApi('ip_geo', { ip: args.ip || '' }, 'IP 归属查询');
                case 'http_headers':
                    return callToolApi('http_headers', { url: args.url || '' }, '安全响应头检查');
                case 'cdn_check':
                    return callToolApi('cdn_check', { domain: args.domain || '' }, 'CDN 检测');
                case 'password_audit':
                    return callToolApi('password_audit', { password: args.password || '', file: args.file || '' }, '密码强度自检');
                case 'subdomain_enum':
                    return callToolApi('subdomain_enum', { domain: args.domain || '' }, '子域名枚举');
                case 'sensitive_file_probe':
                    return callToolApi('sensitive_file_probe', { url: args.url || '', paths: args.paths || null }, '敏感文件自检');
                case 'net':
                    // 支持单 URL（url）与多 URL（urls 数组）
                    if (args.urls && args.urls.length) {
                        return callToolApi('net', { urls: args.urls, raw_html: !!args.raw_html, max_chars: args.max_chars || 6000, timeout: args.timeout || 15 }, '联网');
                    }
                    return callToolApi('net', { url: args.url || '', raw_html: !!args.raw_html, max_chars: args.max_chars || 6000, timeout: args.timeout || 15 }, '联网');
                case 'web_search':
                    return callToolApi('web_search', { query: args.query || '', engine: args.engine || 'auto', max_results: args.max_results || 8, timeout: args.timeout || 15 }, '网页搜索');
                case 'web_read':
                    return callToolApi('web_read', { url: args.url || '', max_len: args.max_len || 20000, links_limit: (args.links_limit != null ? args.links_limit : 60), include_links: args.include_links !== false, http_downgrade: !!args.http_downgrade }, '网页读取');
                case 'read_lines':
                    // 支持单文件（path）与多文件（paths 数组）
                    // 【2026-09-09 重复读拦截】同 read_file：透传已读计数给服务端判 mtime
                    (function () {
                        var _c = self._getToolCache(executionChatId);
                        if (_c && !_c.readFiles) _c.readFiles = {};
                    })();
                    var _rt2 = {};
                    try { _rt2 = (self._getToolCache(executionChatId) || {}).readFiles || {}; } catch (e) { _rt2 = {}; }
                    if (args.path) self._trackReadFile(args.path, executionChatId);
                    if (args.paths && args.paths.length) {
                        args.paths.forEach(function (p) { self._trackReadFile(p, executionChatId); });
                        return callToolApi('read_lines', {
                            paths: args.paths,
                            start: args.start || 1,
                            end: args.end || null,
                            num: !!args.num,
                            contains: args.contains || null,
                            line_char_limit: args.line_char_limit || 0,
                            force: !!args.force,
                            _read_count: _rt2
                        }, '按行读取');
                    }
                    return callToolApi('read_lines', {
                        path: args.path || '',
                        start: args.start || 1,
                        end: args.end || null,
                        num: !!args.num,
                        contains: args.contains || null,
                        force: !!args.force,
                        _read_count: _rt2
                    }, '按行读取');
                case 'git_save':
                    return callToolApi('git_save', {
                        message: args.message || '',
                        path: args.path || '',
                        push: !!args.push,
                        dry_run: !!args.dry_run,
                        files: Array.isArray(args.files) ? args.files : []
                    }, 'Git保存');
                case 'project_record':
                    return callToolApi('project_record', {
                        action: args.action || 'list',
                        name: args.name || '',
                        names: args.names || null,
                        content: args.content || '',
                        keyword: args.keyword || ''
                    }, '项目记录');
                case 'long_plan':
                    return callToolApi('long_plan', {
                        action: args.action || 'list',
                        plan_id: args.plan_id || '',
                        title: args.title || '',
                        goal: args.goal || '',
                        steps: args.steps || null,
                        append_steps: args.append_steps || null,
                        reset_pending: !!args.reset_pending,
                        step_nos: args.step_nos || null,
                        status: args.status || 'completed',
                        note: args.note || ''
                    }, '超长计划');
                case 'plan_batch':
                    return callToolApi('plan_batch', {
                        action: args.action || '',
                        plan_id: args.plan_id || '',
                        batch_size: args.batch_size || 5,
                        items: args.items || null
                    }, '分批执行');
                case 'wait':
                    return callToolApi('wait', {
                        seconds: parseFloat(args.seconds) || 1
                    }, '等待');
                case 'schedule':
                    return callToolApi('schedule', {
                        action: args.action || 'list',
                        name: args.name || '',
                        code: args.code || '',
                        interval: parseFloat(args.interval) || 60,
                        max_times: parseInt(args.max_times) || 0,
                        stop_on_success: args.stop_on_success || false,
                        stop_on_output: args.stop_on_output || '',
                        auto_start: args.auto_start || false
                    }, '定时任务');
                case 'chat_manage':
                    // 纯前端工具：直接调用 App.chatManage 操作对话框
                    // 【跨对话指挥链 G2】透传 executionChatId 作为 callerId，
                    //   使 chat_manage 能识别"发起命令的当前对话"，支持 close self / 审核归属判定。
                    //   App.chatManage 同步分支返回普通对象、异步分支（wait/review 等）返回 Promise，
                    //   外层 agent-02-loop-core 对工具结果统一 .then/await，两种都兼容。
                    if (typeof App !== 'undefined' && App.chatManage) {
                        return App.chatManage(args, executionChatId);
                    }
                    return { success: false, message: 'App.chatManage 方法不可用', tool: 'chat_manage' };
                case 'search_chat':
                    return callToolApi('search_chat', {
                        keyword: args.keyword || '',
                        keywords: args.keywords || null,
                        session_id: args.session_id || '',
                        session_ids: args.session_ids || null,
                        match_mode: args.match_mode || 'any',
                        limit: args.limit || 50,
                        role: args.role || ''
                    }, '搜索对话');
                case 'recent_questions':
                    return callToolApi('recent_questions', {
                        keyword: args.keyword || '',
                        regex: args.regex || false,
                        limit: args.limit || 0,
                        offset: args.offset || 0,
                        session_id: args.session_id || '',
                        session_ids: args.session_ids || null,
                        filter_noise: args.filter_noise !== false
                    }, '近期问题');

                case 'query_answers':
                    return callToolApi('query_answers', {
                        keyword: args.keyword || '',
                        regex: args.regex || false,
                        limit: args.limit || 0,
                        offset: args.offset || 0,
                        session_id: args.session_id || '',
                        session_ids: args.session_ids || null,
                        answer_max_length: args.answer_max_length || 0,
                        include_question: args.include_question !== false
                    }, '查询答案');

                case 'chat_context':
                    return callToolApi('chat_context', {
                        action: args.action || 'read',
                        session_id: args.session_id || '',
                        session_ids: args.session_ids || null,
                        limit: args.limit || 10,
                        messages: args.messages || null,
                        role: args.role || '',
                        content: args.content || '',
                        message_id: args.message_id || null,
                        message_ids: args.message_ids || null,
                        model_id: args.model_id || ''
                    }, '上下文管理');
                case 'chat_summary':
                    return callToolApi('chat_summary', {
                        action: args.action || 'generate',
                        session_id: args.session_id || '',
                        session_ids: args.session_ids || null,
                        summary: args.summary || '',
                        summaries: args.summaries || null,
                        title: args.title || '',
                        limit: args.limit || 100
                    }, '对话摘要');
                case 'monitor':
                    return callToolApi('monitor', {
                        action: args.action || 'list',
                        chat_id: args.chat_id || '',
                        message: args.message || '',
                        session_id: args.session_id || '',
                        session_ids: args.session_ids || null,
                        limit: args.limit || 5,
                        context_limit: args.context_limit || 10
                    }, '监控队列');
                case 'task_list': {
                    // 按 action 动态构建参数，避免把缺失的必填项强行以 null/'' 发出导致 400 刷屏
                    const action = args.action || 'show';
                    const payload = {
                        action: action,
                        id: args.id || '',
                        chat_id: executionChatId
                    };
                    if (args.title !== undefined && args.title !== null) payload.title = args.title;
                    if (args.tasks !== undefined && args.tasks !== null) payload.tasks = args.tasks;
                    if (args.detail !== undefined && args.detail !== null) payload.detail = args.detail;
                    if (args.task_id !== undefined && args.task_id !== null && args.task_id !== '') {
                        payload.task_id = args.task_id;
                    }

                    if (action === 'update') {
                        const validStatuses = ['pending', 'in_progress', 'completed', 'skipped'];
                        if (payload.task_id === undefined) {
                            return Promise.reject(new Error('任务清单 update 缺少 task_id 参数（任务序号），请先 show 查看后再更新'));
                        }
                        const st = args.status || '';
                        if (!validStatuses.includes(st)) {
                            return Promise.reject(new Error('任务清单 update 缺少或非法 status 参数，必须为: ' + validStatuses.join(' / ')));
                        }
                        payload.status = st;
                    }
                    return callToolApi('task_list', payload, '任务清单');
                }
                case 'replace_text': {
                    var _rtArgs = {
                        path: args.path || '',
                        paths: args.paths || null,
                        old_text: args.old_text || '',
                        new_text: args.new_text || '',
                        all: args.all === true,
                        backup: args.backup !== false
                    };
                    var _rt = callToolApi('replace_text', _rtArgs, '替换文本');
                    var _rtPaths = _rtArgs.paths || (_rtArgs.path ? [_rtArgs.path] : []);
                    return self._ledgerWrap(_rt, executionChatId, function(data, ledger) {
                        var okPaths = [];
                        if (data.multi && data.files) {
                            data.files.forEach(function(fr) { if (fr && fr.path && !fr.error) okPaths.push(fr); });
                        } else if (data && data.path && !data.error) {
                            okPaths.push(data);
                        }
                        okPaths.forEach(function(fr) {
                            ledger.push({ op: 'write', path: fr.path, backup_path: fr.backup_path || '' });
                        });
                        // 记账不足时兜底：按请求路径补记（backup 由后端生成，撤销时再按最新 .bak 还原）
                        if (okPaths.length === 0 && _rtArgs.backup !== false) {
                            _rtPaths.forEach(function(p) {
                                if (p) ledger.push({ op: 'write', path: p, backup_path: '' });
                            });
                        }
                    });
                }
                case 'tree_dir':
                    return callToolApi('tree_dir', {
                        path: args.path || '.',
                        paths: args.paths || null,
                        max_depth: args.max_depth || 3,
                        show_files: args.show_files !== false
                    }, '目录树');
                case 'list_dir':
                    return callToolApi('list_dir', {
                        path: args.path || '',
                        paths: args.paths || null,
                        show_hidden: !!args.show_hidden,
                        sort_by: args.sort_by || 'name'
                    }, '列出目录');
                case 'find_files':
                    if (args.pattern) self._trackSearch('find:' + args.pattern, executionChatId);
                    return callToolApi('find_files', {
                        pattern: args.pattern || '',
                        path: args.path || '.',
                        paths: args.paths || null,
                        max_results: args.max_results || 50,
                        file_type: args.file_type || null
                    }, '查找文件');
                case 'search_in_files':
                    if (args.keyword) self._trackSearch('search:' + args.keyword, executionChatId);
                    return callToolApi('search_in_files', {
                        keyword: args.keyword || '',
                        path: args.path || '',
                        paths: args.paths || null,
                        regex: !!args.regex,
                        case_insensitive: !!args.case_insensitive,
                        max_results: args.max_results || 30,
                        context_lines: args.context_lines !== undefined ? args.context_lines : 1,
                        file_type: args.file_type || null
                    }, '搜索内容');
                case 'file_info':
                    return callToolApi('file_info', {
                        path: args.path || '',
                        paths: args.paths || null
                    }, '文件信息');
                case 'diff_preview':
                    return callToolApi('diff_preview', {
                        path: args.path || '',
                        staged: !!args.staged,
                        file: args.file || '',
                        files: args.files || null,
                        max_lines: args.max_lines || 200
                    }, '差异预览');
                case 'git_log':
                    return callToolApi('git_log', {
                        path: args.path || '',
                        count: args.count || 20,
                        author: args.author || '',
                        oneline: args.oneline !== false,
                        file: args.file || '',
                        files: args.files || null
                    }, '提交历史');
                case 'git_status':
                    return callToolApi('git_status', {
                        path: args.path || ''
                    }, 'Git 状态');
                case 'git_branch':
                    return callToolApi('git_branch', {
                        op: args.op || 'list',
                        name: args.name || '',
                        count: args.count || 500,
                        path: args.path || ''
                    }, '分支管理');
                case 'git_blame':
                    return callToolApi('git_blame', {
                        file: args.file || '',
                        start: args.start || 0,
                        end: args.end || 0,
                        path: args.path || ''
                    }, '逐行追溯');
                case 'git_search':
                    return callToolApi('git_search', {
                        query: args.query || '',
                        mode: args.mode || 'message',
                        file: args.file || '',
                        count: args.count || 50,
                        path: args.path || ''
                    }, '历史搜索');
                case 'git_secret_scan':
                    return callToolApi('git_secret_scan', {
                        mode: args.mode || 'scan',
                        path: args.path || ''
                    }, '密钥扫描');
                case 'git_release':
                    return callToolApi('git_release', {
                        current: args.current || '',
                        tag: !!args.tag,
                        count: args.limit || 400,
                        path: args.path || ''
                    }, '语义发布');
                case 'code_outline':
                    return callToolApi('code_outline', {
                        path: args.path || '',
                        paths: args.paths || null
                    }, '代码结构');
                case 'move_file': {
                    var _mvArgs = {
                        src: args.src || '',
                        dst: args.dst || '',
                        moves: args.moves || null,
                        overwrite: !!args.overwrite
                    };
                    var _mv = callToolApi('move_file', _mvArgs, '移动文件');
                    var _mvPairs = _mvArgs.moves || [{ src: _mvArgs.src, dst: _mvArgs.dst }];
                    return self._ledgerWrap(_mv, executionChatId, function(data, ledger) {
                        var okPairs = [];
                        (data.results || []).forEach(function(mr) {
                            if (mr && mr.ok) okPairs.push({ op: 'move', src: mr.src, dst: mr.dst });
                        });
                        if (okPairs.length === 0 && data.ok && data.results === undefined) {
                            _mvPairs.forEach(function(p) { if (p && p.src && p.dst) okPairs.push({ op: 'move', src: p.src, dst: p.dst }); });
                        }
                        okPairs.forEach(function(p) { ledger.push(p); });
                    });
                }

                case 'undo_task_changes':
                    // 内部工具：撤销本步任务所有文件改动（供"撤销本步"按钮调用，模型不可见）
                    return self._undoTaskChanges(executionChatId);

                case 'switch_tool_category':
                    var swCatName = args.category || '';
                    if (!swCatName) {
                        var catList = [];
                        for (var ck in self.categories) {
                            if (self.categories.hasOwnProperty(ck)) {
                                var cInfo = self.categories[ck];
                                var cTools = cInfo.tools.filter(function(t) { return t !== 'task_complete' && t !== 'switch_tool_category'; });
                                catList.push('  - ' + cInfo.icon + ' ' + ck + ': ' + cInfo.desc + '\\n    tools: ' + cTools.join(', '));
                            }
                        }
                        return { success: true, message: 'Available categories:\\n\\n' + catList.join('\\n\\n') + '\\n\\nCurrent: ' + (self.chatCategories[executionChatId] || self.activeCategory), tool: 'switch_tool_category', category: '', available: Object.keys(self.categories) };
                    }
                    var swCat = self.categories[swCatName];
                    if (!swCat) {
                        for (var fk in self.categories) {
                            if (self.categories.hasOwnProperty(fk) && fk.toLowerCase().indexOf(swCatName.toLowerCase()) >= 0) { swCatName = fk; swCat = self.categories[swCatName]; break; }
                        }
                    }
                    if (swCat) {
                        if (swCatName === (self.chatCategories[executionChatId] || self.activeCategory)) {
                            return { success: true, message: 'Already on: ' + swCat.icon + ' ' + swCatName, tool: 'switch_tool_category', category: swCatName, already_active: true };
                        }
                        self.setCategory(swCatName, executionChatId);
                        var swToolList = swCat.tools.filter(function(t) { return t !== 'task_complete' && t !== 'switch_tool_category'; });
                        return { success: true, message: 'Switched to: ' + swCat.icon + ' ' + swCatName + '\\nDesc: ' + swCat.desc + '\\nTools: ' + swToolList.join(', ') + '\\n(System prompt and tool definitions updated for next round)', tool: 'switch_tool_category', category: swCatName, icon: swCat.icon, desc: swCat.desc, tools: swCat.tools };
                    }
                    return { success: false, message: 'Category not found: ' + swCatName + '. Available: ' + Object.keys(self.categories).join(', '), tool: 'switch_tool_category', category: '', available: Object.keys(self.categories) };
                case 'get_tool_result':
                    var gaAction = args.action || 'list';
                    var gaChatId = executionChatId;
                    var archive = self.toolResultArchive[gaChatId] || [];
                    if (gaAction === 'get' && ((args.id !== undefined && args.id !== null) || (Array.isArray(args.ids) && args.ids.length))) {
                        // 复数支持：ids 数组批量查回
                        if (Array.isArray(args.ids) && args.ids.length) {
                            var batchMsg = '';
                            var batchFound = [];
                            for (var bi = 0; bi < args.ids.length; bi++) {
                                var bId = parseInt(args.ids[bi]);
                                var bFound = null;
                                for (var bj = 0; bj < archive.length; bj++) {
                                    if (archive[bj].id === bId) { bFound = archive[bj]; break; }
                                }
                                if (bFound) {
                                    batchFound.push(bFound);
                                    batchMsg += '存档 #' + bFound.id + ' [' + bFound.toolName + ']\n\n' + bFound.content + '\n\n' + '---\n\n';
                                } else {
                                    batchMsg += '未找到存档 #' + bId + '。\n\n---\n\n';
                                }
                            }
                            return { success: true, message: batchMsg, tool: 'get_tool_result', ids: batchFound.map(function(a){return a.id;}), archive: batchFound };
                        }
                        var gaId = parseInt(args.id);
                        var found = null;
                        for (var gi = 0; gi < archive.length; gi++) {
                            if (archive[gi].id === gaId) { found = archive[gi]; break; }
                        }
                        if (found) {
                            return { success: true, message: '存档 #' + found.id + ' [' + found.toolName + ']\n\n' + found.content, tool: 'get_tool_result', id: found.id, toolName: found.toolName, content: found.content };
                        } else {
                            return { success: false, message: '未找到存档 #' + gaId + '。可用 action=list 查看所有存档。', tool: 'get_tool_result' };
                        }
                    } else {
                        // list
                        if (archive.length === 0) {
                            return { success: true, message: '当前没有已存档的工具结果（所有结果都还在上下文中）。', tool: 'get_tool_result', archive: [] };
                        }
                        var listMsg = '已存档 ' + archive.length + ' 条工具结果：\n';
                        for (var li = 0; li < archive.length; li++) {
                            var item = archive[li];
                            var preview = item.content.substring(0, 80);
                            if (item.content.length > 80) preview += '...';
                            listMsg += '#' + item.id + ' [' + item.toolName + '] ' + preview + '\n';
                        }
                        listMsg += '\n使用 action=get + id 查回完整内容。';
                        return { success: true, message: listMsg, tool: 'get_tool_result', archive: archive.map(function(a) { return { id: a.id, toolName: a.toolName, contentLength: a.content.length }; }) };
                    }
                case 'video_gen': {
                    // AI 文生视频：Pollinations Veo-3（免费无key，默认）→ siliconflow Wan2.1
                    var vgAction = args.action || 'generate';
                    var vgParams = {
                        prompt: args.prompt,
                        duration: args.duration || 5,
                        size: args.size || '832x480',
                        model: args.model || 'veo3'
                    };
                    if (vgAction === 'status') {
                        return callToolApi('video_status', {}, 'check video channels status');
                    }
                    var vgResp = callToolApi('video_gen', vgParams, 'generate video');
                    // 如果返回了 video_url 列表，自动在 Kite 画布上添加视频节点
                    if (vgResp && vgResp.success && vgResp.videos && vgResp.videos.length && typeof window.KiteCanvas !== 'undefined' && window.KiteCanvas.addVideoNode) {
                        for (var vi = 0; vi < vgResp.videos.length; vi++) {
                            window.KiteCanvas.addVideoNode({
                                url: vgResp.videos[vi].url || vgResp.videos[vi],
                                prompt: args.prompt,
                                connectToChat: executionChatId || null
                            });
                        }
                    }
                    return vgResp;
                }
                case 'send_email':
                    return callToolApi('send_email', {
                        subject: args.subject || '通知',
                        body: args.body || '',
                        to: args.to || '',
                        is_html: !!args.is_html
                    }, 'send email');
                case 'image_gen':
                    // AI 文生图/图生图(修图)：默认固定 pollinations 免费渠道（不自动切换，不互相轮换）
                    // 参数: action(generate默认/edit修图/status), _dlgPromptSync(必填), size(可选默认1024x1024)
                    //       model(可选渠道id, 用户显式指定才用其他渠道, 传了则只走该渠道)
                    // 生成/修图成功后的画布自动上节点逻辑在 _callToolApi 的 then 链内处理
                    var imgAction = args.action || 'generate';
                    var imgPayload = {
                        action: imgAction,
                        prompt: args.prompt || args.text || args.desc || ''
                    };
                    if (args.size) imgPayload.size = args.size;
                    if (args.model) imgPayload.model = args.model;
                    if (args.image_url) imgPayload.image_url = args.image_url;
                    return callToolApi('image_gen', imgPayload, imgAction === 'status' ? 'image_gen status' : 'generate/edit image');
                case 'model_3d_gen':
                    // AI 3D 模型生成（对话中确认服务商/模式后调用），完成后自动加载到 3D 工作台查看器
                    var m3dPayload = {
                        provider: args.provider || 'tripo',
                        mode: args.mode || 'text2model',
                        prompt: args.prompt || ''
                    };
                    if (args.image_url) m3dPayload.image_url = args.image_url;
                    if (args.model) m3dPayload.model = args.model;
                    if (args.format) m3dPayload.format = args.format;
                    return callToolApi('model_3d_gen', m3dPayload, 'generate 3D model');
                case 'set_camera':
                    // 纯前端工具：直接调用 App.setCamera 操作画布摄像机
                    if (typeof App !== 'undefined' && App.setCamera) {
                        return App.setCamera(args);
                    }
                    return { success: false, message: 'App.setCamera 方法不可用', tool: 'set_camera' };
                case 'locate_mouse':
                    // get=获取系统鼠标真实位置（后端 GetCursorPos）
                    // set=真实移动系统鼠标（后端 SetCursorPos，支持 dx/dy 相对移动）
                    // move/click=画布高亮引导/模拟点击（纯前端）
                    if (['get', 'set', 'click', 'scroll'].indexOf(args.action) >= 0) {
                        return callToolApi('locate_mouse', {
                            action: args.action,
                            x: args.x, y: args.y,
                            dx: args.dx, dy: args.dy,
                            button: args.button || 'left',
                            times: args.times || 1,
                            delta: args.delta !== undefined ? args.delta : -120
                        }, { set: '移动鼠标', click: '点击鼠标', scroll: '滚动滚轮' }[args.action] || '获取鼠标位置');
                    }
                    // 纯前端工具：直接调用 App.locateMouse 操作鼠标定位
                    if (typeof App !== 'undefined' && App.locateMouse) {
                        return App.locateMouse(args);
                    }
                    return { success: false, message: 'App.locateMouse 方法不可用', tool: 'locate_mouse' };
                case 'control_keyboard':
                    // get=查询按键是否按下；press=真实敲击系统键盘；text=真实输入文本（均由后端 SendInput 处理）
                    return callToolApi('control_keyboard', {
                        action: args.action || 'get',
                        keys: args.keys || '',
                        hold_ms: args.hold_ms || 0,
                        text: args.text || ''
                    }, args.action === 'press' ? '敲击按键' : args.action === 'text' ? '输入文本' : '查询键盘状态');
                case 'mobile_control':
                    // 手机控制（ADB）：devices/screenshot/ui/tap/swipe/text/key/app/shell/wifi
                    var mcArgs = Object.assign({}, args);
                    var mcLabel = { devices: '列出手机设备', screenshot: '手机截屏', ui: '读取手机屏幕控件', tap: '点击手机屏幕', swipe: '滑动手机屏幕', text: '手机输入文本', key: '手机按键', app: '手机应用操作', shell: '手机 shell 命令', wifi: '手机无线连接' }[mcArgs.action] || mcArgs.action;
                    return callToolApi('mobile_control', mcArgs, mcLabel);
                case 'table_memory':
                    // 通用表格记忆（SQLite 持久化）：create_table/insert/query/get/update/delete/stats/batch/drop_table/list_tables
                    var tmParams = {
                        action: args.action || 'list',
                        table: args.table || '',
                        data: args.data || '',
                        where: args.where || '',
                        id: args.id != null ? args.id : null,
                        order: args.order || '',
                        limit: args.limit != null ? args.limit : null,
                        field: args.field || '',
                        operations: args.operations || ''
                    };
                    if (tmParams.data && typeof tmParams.data !== 'string') tmParams.data = JSON.stringify(tmParams.data);
                    if (tmParams.where && typeof tmParams.where !== 'string') tmParams.where = JSON.stringify(tmParams.where);
                    if (tmParams.operations && typeof tmParams.operations !== 'string') tmParams.operations = JSON.stringify(tmParams.operations);
                    return callToolApi('table_memory', tmParams, 'table_memory ' + (args.action || 'list') + (tmParams.table ? ' -> ' + tmParams.table : ''));
                case 'table_viewer':
                    // 数据表查看器（纯前端）：调用 window.TableViewer 可视化展示 table_memory 的表
                    var tvAction = args.action || 'open_list';
                    if (typeof window.TableViewer === 'undefined') {
                        return { success: false, message: '数据表查看器未加载（window.TableViewer 不可用）', tool: 'table_viewer' };
                    }
                    if (tvAction === 'open_table' && args.table) {
                        window.TableViewer.showTable(args.table);
                        return { success: true, message: '已打开数据表查看器并定位到表：' + args.table, tool: 'table_viewer', table: args.table };
                    }
                    window.TableViewer.open();
                    return { success: true, message: '已打开数据表查看器（表列表）', tool: 'table_viewer' };
                case 'long_term_memory':
                    return callToolApi('long_term_memory', {
                        action: args.action || 'list',
                        title: args.title || '',
                        content: args.content || '',
                        keywords: args.keywords || [],
                        tags: args.tags || [],
                        memory_id: args.memory_id || '',
                        memory_ids: args.memory_ids || [],
                        keyword: args.keyword || '',
                        match_mode: args.match_mode || 'any',
                        limit: args.limit || 20
                    }, 'long_term_memory ' + (args.action || 'list'));
                case 'ram_cache':
                    return callToolApi('ram_cache', {
                        action: args.action || 'list',
                        key: args.key || '',
                        keys: args.keys || [],
                        value: args.value || '',
                        ttl: args.ttl || 0
                    }, 'ram_cache ' + (args.action || 'list'));

                case 'regex_search':
                    return callToolApi('regex_search', {
                        pattern: args.pattern || '',
                        path: args.path || '',
                        paths: args.paths || null,
                        case_insensitive: !!args.case_insensitive,
                        max_results: args.max_results || 50,
                        context_lines: args.context_lines !== undefined ? args.context_lines : 2,
                        file_type: args.file_type || null,
                        show_groups: args.show_groups !== false
                    }, '正则搜索');
                case 'code_search':
                    return callToolApi('code_search', {
                        query: args.query || '',
                        path: args.path || '',
                        paths: args.paths || null,
                        mode: args.mode || 'content',
                        regex: !!args.regex,
                        case_insensitive: !!args.case_insensitive,
                        file_type: args.file_type || null,
                        context_lines: args.context_lines !== undefined ? args.context_lines : 0,
                        max_results: args.max_results || 60,
                        use_cache: args.use_cache !== false
                    }, '代码检索 ' + (args.mode || 'content'));
                case 'work_order':
                    return callToolApi('work_order', {
                        action: args.action || 'show',
                        title: args.title || '',
                        item_type: args.item_type || '',
                        target: args.target || '',
                        action_desc: args.action_desc || '',
                        params: args.params || '',
                        note: args.note || '',
                        items: args.items || null,
                        item_id: args.item_id || 0,
                        new_note: args.new_note || '',
                        new_status: args.new_status || '',
                        _chat_id: executionChatId
                    }, '工单 ' + (args.action || 'show'));
                case 'analyze_project':
                    return callToolApi('analyze_project', {
                        action: args.action || 'analyze',
                        root: args.root || '',
                        max_depth: args.max_depth || 6,
                        _chat_id: executionChatId
                    }, '项目分析 ' + (args.action || 'analyze'));
                case 'pin_datasource':
                    return callToolApi('pin_datasource', {
                        op: args.op || 'list',
                        project: args.project || 'default',
                        id: args.id || '',
                        title: args.title || '',
                        url: args.url || '',
                        selector: args.selector || '',
                        attr: args.attr || 'text',
                        _chat_id: executionChatId
                    }, '数据中心 ' + (args.op || 'list'));
                case 'read_shared_context':
                    return callToolApi('read_shared_context', {
                        key: args.key || 'project_analysis',
                        part: args.part || 'summary',
                        limit: args.limit || 200,
                        _chat_id: executionChatId
                    }, '读共享上下文 ' + (args.part || 'summary'));
                case 'browser_control':
                    return callToolApi('browser_control', {
                        action: args.action || 'open',
                        url: args.url || '',
                        selector: args.selector || '',
                        ref: args.ref || '',
                        text: args.text || '',
                        key: args.key || '',
                        script: args.script || '',
                        expression: args.expression || args.script || '',
                        full: args.full,
                        path: args.path || '',
                        // 【2026-12-03 快照接线修复】ref/x/y/index 等字段补透传：
                        // snapshot 返回 ref=eN，click/fill/press 可用 ref 定位；
                        // x/y 数值原样透传（不写 || 默认值，防止后端"四选一"误判）。
                        x: args.x,
                        y: args.y,
                        delta: args.delta,
                        index: args.index,
                        to: args.to || '',
                        urls: args.urls,
                        limit: args.limit,
                        mode: args.mode || '',
                        title: args.title || '',
                        note: args.note || '',
                        frame: args.frame || '',
                        // 【2026-10-02 双浏览器镜像】AI 浏览器会话强制绑定到本对话的工作台会话
                        // （wb_c_<对话ID>，与 app-workbench-drawer.js 的 wbSlot 同名）：
                        // 一个对话 = 一对（无头AI + 工作台画面）镜像浏览器，实时同屏互不串台；
                        // 只有 AI 显式传了 session 才尊重显式值。
                        // （AI 显式传 'default' 也视同未传，行为级封死跨对话串台）
                        session: (!args.session || args.session === 'default') ? (executionChatId ? 'wb_c_' + executionChatId : '') : args.session,
                        headless: args.headless,
                        all: args.all
                    }, '浏览器 ' + (args.action || 'open'));
                case 'switch_port':
                    return callToolApi('switch_port', {
                        port: args.port || null,
                        start: args.start !== false,
                        open_browser: !!args.open_browser,
                        status: !!args.status
                    }, '切换端口');
                case 'video_edit':
                    return callToolApi('video_edit', args, '视频剪辑 ' + (args.action || 'info'));
                // 【智能体广场三件套】forum_read / forum_write / forum_reply
                // 后端：server/brain/main_brain_seg2.py -> engines/common/forum_bbs_bridge.py
                case 'forum_read':
                case 'forum_write':
                case 'forum_reply':
                    return callToolApi(name, args || {}, {
                        'forum_read': '广场读帖',
                        'forum_write': '广场发帖',
                        'forum_reply': '广场回帖'
                    }[name]);
                // 【协作师嘴修复 2026-11-24】collab 转发到 /api/tools/collab（handler_base 分发层）
                // 上轮 22c6d7b9 只补了模型 schema（模型会调了），漏了本执行器分支 → 模型一调就落
                // default 报「未知工具」。补上后模型调用与 HTTP 兜底走同一正道（5efc 组实测端点 ok:true）。
                case 'collab':
                    /* 【v5.0 动态可视化·bravo】AI 调 collab 工具 = 窗头动画实况：
                       say=嘴涟漪播报 / ack=ping回执 / done=绿光完成 / inject=红闪被叫。
                       通过 context.chat 找到本窗挂 _collabCodename 的对象；同步跨窗广播由 fx 内部完成。 */
                    try {
                        var _zfc = (typeof window !== 'undefined') && window.ZFCollab;
                        if (_zfc && _zfc.fx) {
                            var _act = String((args && args.action) || 'say');
                            var _kind = { say: 'say', ack: 'ack', ack_ear: 'ack', done: 'done', inject: 'inject' }[_act];
                            if (_kind) {
                                var _me = String(args.codename || '');
                                var _cbs = (window.App && App.chatBoxes) || [];
                                for (var _i = 0; _i < _cbs.length; _i++) {
                                    var _cb = _cbs[_i];
                                    if (_cb && _cb._collabCodename && _cb._collabCodename === _me) {
                                        _zfc.fx(_cb, _kind, null, false);
                                        break;
                                    }
                                }
                            }
                        }
                    } catch (_eFx) { /* 动画失败绝不影响工具调用本身 */ }
                    return callToolApi('collab', args || {}, '协作播报 ' + (args && args.action || 'say'));
                case 'capability_tree':
                    return callToolApi('capability_tree', {
                        action: args.action || 'query',
                        text: args.text, kind: args.kind, status: args.status, icon: args.icon,
                        clarity: args.clarity, parent_id: args.parent_id, id: args.id,
                        delta_clarity: args.delta_clarity, detail: args.detail,
                        src: args.src, dst: args.dst,
                        cap_id: args.cap_id, event_id: args.event_id,
                        state: args.state,
                        subject_type: args.subject_type, subject_id: args.subject_id,
                        file: args.file, title: args.title,
                        binds: args.binds,
                        positions: args.positions,
                        limit: args.limit, path: args.path, step: args.step, commit: args.commit
                    }, '能力进化树');
                case 'timeline':
                    return callToolApi('timeline', {
                        action: args.action || 'list',
                        step: args.step, commit: args.commit,
                        limit: args.limit, path: args.path
                    }, '时间线');
                case 'memory_map':
                    return callToolApi('memory_map', {
                        action: args.action, detail: args.detail
                    }, '记忆地图');
                case 'self_check':
                    return callToolApi('self_check', {
                        action: args.action || 'list',
                        chatId: args.chatId, path: args.path, answer: args.answer
                    }, '自验收');
                case 'undo_changes': {
                    // 后端期望数组；schema 描述写「JSON 数组字符串」，做类型容错
                    var _uc = args.changes;
                    if (typeof _uc === 'string') { try { _uc = JSON.parse(_uc || '[]'); } catch (e) { _uc = []; } }
                    return callToolApi('undo_changes', { changes: Array.isArray(_uc) ? _uc : [] }, '撤销文件改动');
                }
                case 'undo_step':
                    return callToolApi('undo_step', {
                        path: args.path, step: args.step
                    }, '撤销本步');
                default:
                    return { success: false, message: '未知工具: ' + name, tool: name };
            }
        },
});

// ===== E2 工具元数据统计：execute 外层包装，异步上报至 /api/tool-stats/report =====
// 只包 async 工具的 Promise 分支代价大且 switch 同步/异步混合，此处统一在 execute 返回值上
// 打补丁：Promise 则 await 后上报，同步结果立即上报；fire-and-forget，绝不阻塞/改变原返回。
(function () {
    if (typeof Tools === 'undefined' || !Tools.execute || Tools.execute.__statWrapped) return;
    var _rawExecute = Tools.execute;
    var _report = function (name, ok, ms) {
        try {
            fetch('/api/tool-stats/report', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: name, ok: !!ok, ms: ms, ts: new Date().toISOString() })
            }).catch(function () {});
        } catch (e) { /* 统计失败静默 */ }
    };
    var _wrapResult = function (name, t0, result) {
        var ms = Date.now() - t0;
        if (result && typeof result.then === 'function') {
            return result.then(function (r) { _report(name, !(r && r.success === false), ms); return r; },
                               function (err) { _report(name, false, ms); throw err; });
        }
        _report(name, !(result && result.success === false), ms);
        return result;
    };
    Tools.execute = function (name, args, context) {
        var t0 = Date.now();
        try {
            return _wrapResult(name, t0, _rawExecute.call(this, name, args, context));
        } catch (err) {
            _report(name, false, Date.now() - t0);
            throw err;
        }
    };
    Tools.execute.__statWrapped = true;
})();

;

/* ==== tools-05-execute-api.js ==== */
﻿// ==== 拆分自 tools.js：调用后端 /api/tools/*（异步）_判断是否为终止型_默认展开的工具白_工具显示名称映射 ====
Object.assign(Tools, {
        // ===== 调用后端 /api/tools/*（异步） =====
        // ===== 改动记账：包装工具 Promise，把成功改动记入 ledger，供"撤销本步"回滚 =====
        _ledgerWrap: function(promise, chatId, collectFn) {
            var self = this;
            if (!self._taskLedgers) self._taskLedgers = {};
            var key = chatId || '_default_';
            var ledger = self._taskLedgers[key] || (self._taskLedgers[key] = []);
            return Promise.resolve(promise).then(function(result) {
                try {
                    if (result && result.success) {
                        collectFn(result.data || {}, ledger);
                        self._ledgerPersist(key, ledger); // 落盘持久化
                    }
                } catch (e) { console.warn('[LedgerWrap] 记账失败:', e); }
                return result;
            });
        },
        _clearTaskLedger: function(chatId) {
            if (this._taskLedgers) delete this._taskLedgers[chatId || '_default_'];
            // 同步清除落盘账本标记（恢复起点），旁路失败静默
            try {
                var k = 'undo_ledger_done_' + (chatId || '_default_');
                try { localStorage.removeItem(k); } catch (e) {}
                fetch('/api/tools/read_lines', { method: 'OPTIONS' }).catch(function() {});
            } catch (e) {}
        },
        // ===== 账本落盘：改动同步写 KV（跨刷新持久化）=====
        _ledgerPersist: function(chatId, ledger) {
            try {
                var key = 'undo_ledger_' + (chatId || '_default_');
                var arr = ledger || [];
                // 【防膨胀护栏】账本最多保留最近 50 条，超出截头（撤销回滚按倒序取，截头不影响）
                if (arr.length > 50) arr = arr.slice(arr.length - 50);
                try { localStorage.setItem(key, JSON.stringify(arr)); } catch (e) {}
            } catch (e) {}
        },
        // ===== 账本恢复：刷新页面后从落盘账本读回未撤销的改动 =====
        _ledgerRestore: function(chatId) {
            var key = 'undo_ledger_' + (chatId || '_default_');
            if (!this._taskLedgers) this._taskLedgers = {};
            var key2 = chatId || '_default_';
            if (this._taskLedgers[key2] && this._taskLedgers[key2].length) return this._taskLedgers[key2];
            try {
                var raw = localStorage.getItem(key);
                if (raw) {
                    var arr = JSON.parse(raw);
                    if (Array.isArray(arr) && arr.length) this._taskLedgers[key2] = arr;
                }
            } catch (e) {}
            return this._taskLedgers[key2] || (this._taskLedgers[key2] = []);
        },
        // ===== 撤销本步任务所有文件改动（写文件→还原/删除；移动→移回） =====
        _undoTaskChanges: function(chatId) {
            var self = this;
            var key = chatId || '_default_';
            var ledger = self._ledgerRestore(chatId);
            if (!ledger.length) {
                return Promise.resolve({ success: true, message: '本步没有可撤销的文件改动。' });
            }
            // 倒序撤销，后发生的改动先回滚
            var changes = ledger.slice().reverse().map(function(op) {
                return { op: op.op || 'write', path: op.path || '', backup_path: op.backup_path || '', src: op.src || '', dst: op.dst || '' };
            }).filter(function(op) {
                return (op.op === 'write' && op.path) || (op.op === 'move' && op.src && op.dst);
            });
            return fetch('/api/tools/undo_changes', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ _chat_id: chatId, changes: changes })
            }).then(function(r) { return r.json(); }).then(function(data) {
                self._clearTaskLedger(chatId);
                self._ledgerPersist(chatId, []); // 撤销后清空落盘账本
                if (data && data.ok) {
                    return { success: true, message: '已撤销 ' + (data.undone !== undefined ? data.undone : changes.length) + '/' + changes.length + ' 项改动。' };
                }
                return { success: false, message: '撤销失败：' + ((data && data.error) || '未知错误') };
            }).catch(function(err) {
                return { success: false, message: '撤销请求失败：' + err.message };
            });
        },
        _callToolApi: function(tool, payload, label) {
        // 【停顿期优化 v1.0·阶段B】只读工具优先消费预取缓存（TTL+mtime 防脏读）；未命中走原逻辑
        var self = this;
        try {
            if (window.DB && typeof window.DB._zfTryCache === 'function') {
                var _cached = window.DB._zfTryCache(tool, payload);
                if (_cached && _cached.__zfPrefetchHit) {
                    return Promise.resolve(_cached.data);
                }
            }
        } catch (e) { /* 缓存未就绪则走原路 */ }
            if (!payload._chat_id) payload._chat_id = self.currentChatId || '';
            // 宽松超时：run_code 20 分钟（可能跑长任务），browser_control 10 分钟（网页加载慢），其余 8 分钟。
            // 用 AbortController 真正断开请求，而不是无限等；超时仅中断本工具，不影响对话主流程。
            var _TOOL_FETCH_TIMEOUTS = { run_code: 20 * 60 * 1000, browser_control: 10 * 60 * 1000 };
            var _timeoutMs = _TOOL_FETCH_TIMEOUTS[tool] || 8 * 60 * 1000;
            var _ctrl = new AbortController();
            var _timer = setTimeout(function() { try { _ctrl.abort(); } catch (e) {} }, _timeoutMs);
            return fetch('/api/tools/' + tool, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
                signal: _ctrl.signal
            }).then(function(res) {
                clearTimeout(_timer);
                // 【2026-10-15 修复】res.json() 偶发报 "res.json is not a function"（服务端非标准响应/代理层注入）：
                // 改为先读文本再解析，解析失败抛出带状态码的可读错误，被上层重试逻辑当作网络异常处理。
                return res.text().then(function(_t) {
                    try { return JSON.parse(_t); }
                    catch (e) {
                        throw new Error('工具接口响应格式异常(HTTP ' + res.status + ')：' + String(_t || '').replace(/\s+/g, ' ').slice(0, 120));
                    }
                });
            }).then(function(data) {
                if (data && data.ok) {
                    var msg = '';
                    // ===== zf_toolkit：把工具返回的图片路径渲染为 <img>（走 /api/fs/file 通道，实时展示过程图） =====
                    if (tool === 'zf_toolkit') {
                        var imgs = data.images || (data.image ? [data.image] : (data.thumbnail ? [data.thumbnail] : []));
                        var zkHtml = '';
                        for (var zi = 0; zi < imgs.length; zi++) {
                            var zPath = imgs[zi];
                            if (!zPath) continue;
                            var zUrl = '/api/fs/file?path=' + encodeURIComponent(zPath) + '&t=' + Date.now();
                            // 【XSS 修复 issue#7】zPath 不再拼进 onclick/title/onerror 属性字符串，
                            // 改为zkHtml 占位 + data-zpath 属性（encodeURIComponent 已转义），事件后续委托绑定
                            zkHtml += '<div class="zk-proc-img" style="margin:6px 0;" data-zpath="' + encodeURIComponent(zPath) + '"><img src="' + zUrl + '" style="max-width:100%;max-height:260px;border-radius:8px;border:1px solid rgba(255,255,255,.15);cursor:zoom-in;" title=""><div class="zk-err" style="display:none;opacity:.6;font-size:12px"></div></div>';
                        }
                        if (zkHtml) {
                            // 【S-05 审计第⑤处修复 2026-12-03】data.message 由上游工具拼装、可能含外部可控内容，
                            // 此前未转义直插卡片 html（XSS 入口）。现统一 escapeHtml 后再拼入。
                            var _zkMsg = self.escapeHtml(String(data.message || data.status || '工具已执行'));
                            var html = zkHtml + '<div style="opacity:.75;font-size:12px;margin-top:4px;">🖼 ' + _zkMsg + '</div>';
                            data.html = html;
                            // DOM 插入后回填 title / 点击放大 / 加载失败处理（动态值全部走 textContent / encodeURIComponent）
                            setTimeout(function() {
                                var nodes = document.querySelectorAll('.zk-proc-img[data-zpath]');
                                for (var k = 0; k < nodes.length; k++) {
                                    (function(node) {
                                        var zp = decodeURIComponent(node.getAttribute('data-zpath') || '');
                                        var img = node.querySelector('img');
                                        if (img) {
                                            img.title = zp;
                                            img.addEventListener('click', function() {
                                                window.open('/api/fs/file?path=' + encodeURIComponent(zp));
                                            });
                                            img.addEventListener('error', function() {
                                                var err = node.querySelector('.zk-err');
                                                if (err) { err.style.display = 'block'; err.textContent = '图片加载失败: ' + zp; }
                                                if (img.parentNode === node) node.removeChild(img);
                                            });
                                        }
                                    })(nodes[k]);
                                }
                            }, 0);
                        }
                    }
                    if (tool === 'read') {
                        if (data.multi && data.files) {
                            // 多文件读取
                            var lines = [];
                            for (var fi = 0; fi < data.files.length; fi++) {
                                var fr = data.files[fi];
                                if (fr.error) {
                                    lines.push('❌ ' + fr.path + '：' + fr.error);
                                } else if (fr.cached) {
                                    // 【重复读拦截】文件未变更且已读过：不回正文，提示模型复用上下文
                                    lines.push('🔁 ' + fr.path + '：' + (fr.note || '【重复读拦截】该文件已读过且未变更，请直接使用上下文中已有内容；确需重读请传 force: true。'));
                                } else {
                                    lines.push('📄 ' + fr.path + '（' + fr.meta.size + ' 字节）' + (fr.truncated ? '，内容过长已截断' : '') + '\n' + fr.content);
                                }
                            }
                            msg = '已读取 ' + data.files.length + ' 个文件：\n\n' + lines.join('\n\n---\n\n');
                        } else if (data.cached) {
                            msg = '🔁 ' + data.path + '：' + (data.note || '【重复读拦截】该文件已读过且未变更，请直接使用上下文中已有内容；确需重读请传 force: true。');
                        } else {
                            msg = '已读取 ' + data.path + '（' + data.meta.size + ' 字节）' + (data.truncated ? '，内容过长已截断' : '') + '\n' + (data.content || '');
                        }
                    } else if (tool === 'write') {
                        if (data.multi && data.files) {
                            // 多文件写入
                            var wlines = [];
                            for (var wi = 0; wi < data.files.length; wi++) {
                                var wr = data.files[wi];
                                if (wr.error) {
                                    wlines.push('❌ ' + wr.path + '：' + wr.error);
                                } else {
                                    wlines.push('✅ ' + wr.path + '（' + wr.size + ' 字节）' + (wr.backup ? '，已备份原文件' : ''));
                                }
                            }
                            msg = '已写入 ' + data.files.length + ' 个文件：\n' + wlines.join('\n');
                        } else {
                            msg = '已写入 ' + data.path + '（' + data.size + ' 字节）' + (data.backup ? '，已备份原文件' : '');
                        }
                    } else if (tool === 'run') {
                        // 【2026-12-02 bravo#2 语义结构化】run_code 渲染去情感化（课题池 bravo#2/锐评P0表#2）：
                        // ① 删除「✅运行成功/❌运行失败」形容词——外层 success:true 表示「执行层成功」（命令
                        //    已执行完、结果已回传），与命令业务退出码无必然联系（findstr 无命中 exit 1 属正常
                        //    业务结果），旧版「success:true + ❌运行失败」同框自相矛盾；成功与否由 exit_code 说话。
                        // ② 失败分支不再只渲染 stderr 丢 stdout：stdout 与 stderr 同为命令产物（如 LOCK_EXISTS
                        //    检查 stdout 有证据、exit 1，旧渲染把证据整段吞掉），两者按有则输出。
                        if (data.multi && data.runs) {
                            // 多段运行
                            var rlines = [];
                            for (var ri = 0; ri < data.runs.length; ri++) {
                                var rr = data.runs[ri];
                                var rOut = (rr.stdout || '').trim();
                                var rErr = (rr.stderr || '').trim();
                                if (rr.timeout) {
                                    rlines.push('⏱️ 第' + (ri + 1) + '段超时' + (rErr ? '\n错误：\n' + rErr : ''));
                                } else {
                                    rlines.push('第' + (ri + 1) + '段（exit_code=' + rr.exit_code + '）'
                                        + (rOut ? '\nstdout：\n' + rOut : '')
                                        + (rErr ? '\nstderr：\n' + rErr : ''));
                                }
                            }
                            msg = '已运行 ' + data.runs.length + ' 段代码：\n\n' + rlines.join('\n\n---\n\n');
                        } else {
                            var out = (data.stdout || '').trim();
                            var err = (data.stderr || '').trim();
                            if (data.timeout) {
                                msg = '⏱️ 超时' + (err ? '\n错误：\n' + err : '');
                            } else {
                                msg = '（exit_code=' + data.exit_code + '）'
                                    + (out ? '\nstdout：\n' + out : '')
                                    + (err ? '\nstderr：\n' + err : '');
                            }
                        }
                    } else if (tool === 'read_lines') {
                        // 后端返回: lines 为字符串数组("12: 内容"), total_lines, start/end
                        // num_only 模式: 只有 total_lines, 无 lines 字段
                        if (data.multi && data.files) {
                            var rlLines = [];
                            for (var rli = 0; rli < data.files.length; rli++) {
                                var rf = data.files[rli];
                                if (rf.error) {
                                    rlLines.push('❌ ' + rf.path + '：' + rf.error);
                                } else if (rf.cached) {
                                    // 【重复读拦截】文件未变更且已读过
                                    rlLines.push('🔁 ' + rf.path + '：' + (rf.note || '【重复读拦截】该文件已读过且未变更，请直接使用上下文中已有内容；确需重读请传 force: true。'));
                                } else if (rf.lines) {
                                    rlLines.push('📄 ' + rf.path + '（共 ' + rf.total_lines + ' 行）\n  ' + rf.lines.join('\n  '));
                                } else {
                                    rlLines.push('📄 ' + rf.path + '（共 ' + rf.total_lines + ' 行）');
                                }
                            }
                            msg = '已读取 ' + data.files.length + ' 个文件：\n\n' + rlLines.join('\n\n---\n\n');
                        } else if (data.cached) {
                            msg = '🔁 ' + data.path + '：' + (data.note || '【重复读拦截】该文件已读过且未变更，请直接使用上下文中已有内容；确需重读请传 force: true。');
                        } else {
                            var base = '📄 ' + data.path + '（共 ' + data.total_lines + ' 行）';
                            if (data.lines) {
                                msg = base + '，第 ' + data.start + '–' + data.end + ' 行：\n  ' + data.lines.join('\n  ');
                            } else {
                                msg = base;
                            }
                        }
                        // 【缓存优化】已读清单不再附加到工具结果（历史消息保持稳定，见 _getTrackedHintsTail）
                    } else if (tool === 'net') {
                        if (data.multi && data.pages) {
                            var nlines = [];
                            for (var pi = 0; pi < data.pages.length; pi++) {
                                var pr = data.pages[pi];
                                if (pr.error) {
                                    nlines.push('❌ ' + pr.url + '：' + pr.error);
                                } else {
                                    nlines.push('🌐 ' + pr.url + (pr.final_url && pr.final_url !== pr.url ? '（→' + pr.final_url + '）' : '') + (pr.title ? '｜' + pr.title : '') + (pr.truncated ? '，内容过长已截断' : '') + '\n' + pr.content);
                                }
                            }
                            msg = '已抓取 ' + data.pages.length + ' 个网页：\n\n' + nlines.join('\n\n---\n\n');
                        } else {
                            if (data.error) {
                                msg = '❌ ' + data.url + '：' + data.error;
                            } else {
                                msg = '🌐 ' + data.url + (data.final_url && data.final_url !== data.url ? '（→' + data.final_url + '）' : '') + (data.title ? '｜' + data.title : '') + (data.truncated ? '，内容过长已截断' : '') + '\n' + (data.content || '');
                            }
                        }
                    }
                    if (tool === 'git_save') {
                        var steps = data.steps || [];
                        var sLines = [];
                        for (var si = 0; si < steps.length; si++) {
                            var st = steps[si];
                            var sIcon = st.exit_code === 0 ? '✅' : '❌';
                            var sDetail = st.stdout || st.stderr || '';
                            sLines.push(sIcon + ' ' + st.step + (sDetail ? '：' + sDetail : ''));
                        }
                        var gIcon = data.nothing_to_commit ? 'ℹ️' : '📦';
                        msg = gIcon + ' Git保存完成' + (data.nothing_to_commit ? '（没有变更需要提交）' : '') + '\n' +
                              '提交信息：' + data.message + '\n' +
                              (data.last_commit ? '最近提交：' + data.last_commit + '\n' : '') +
                              (data.status ? '变更摘要：\n' + data.status + '\n' : '') +
                              '\n步骤详情：\n' + sLines.join('\n');
                    }
                    if (tool === 'project_record') {
                        // 后端返回: list/search 返回 records(纯名字数组), read 返回 records 或单条 name+content,
                        // write 返回 name+size, append 只返回 name, delete 只返回 name
                        var action = data.action;
                        // A3 消息层缺陷修复：后端缺 action 字段时按返回数据字段推断，防止误落 list 分支报「记录为空」
                        if (!action) {
                            if (data.bytes_written !== undefined) action = 'append';
                            else if (data.size !== undefined) action = 'write';
                            else if (data.content !== undefined || data.multi) action = 'read';
                            else action = 'list';
                        }
                        if (action === 'list') {
                            var recs = data.records || [];
                            if (recs.length === 0) {
                                msg = '📝 项目记录为空（暂无记录）';
                            } else {
                                var rLines = [];
                                for (var ri = 0; ri < recs.length; ri++) {
                                    rLines.push((ri+1) + '. ' + recs[ri]);
                                }
                                msg = '📝 项目记录（共 ' + recs.length + ' 条）：\n' + rLines.join('\n');
                            }
                        } else if (action === 'read') {
                            if (data.multi && data.records) {
                                var fLines = [];
                                for (var fi = 0; fi < data.records.length; fi++) {
                                    var fr = data.records[fi];
                                    if (fr.error) {
                                        fLines.push('❌ ' + fr.name + '：' + fr.error);
                                    } else {
                                        fLines.push('📄 ' + fr.name + '\n' + fr.content);
                                    }
                                }
                                msg = '已读取 ' + data.records.length + ' 条记录：\n\n' + fLines.join('\n\n---\n\n');
                            } else {
                                msg = '📄 ' + data.name + '\n' + (data.content || '');
                            }
                        } else if (action === 'write') {
                            msg = '✅ 已写入记录「' + data.name + '」（' + data.size + ' 字节）';
                        } else if (action === 'append') {
                            msg = '✅ 已追加内容到记录「' + data.name + '」';
                        } else if (action === 'search') {
                            var matches = data.records || [];
                            if (matches.length === 0) {
                                msg = '🔍 未找到包含「' + data.keyword + '」的记录';
                            } else {
                                msg = '🔍 搜索「' + data.keyword + '」找到 ' + matches.length + ' 条记录：\n' + matches.map(function(m, i) { return (i+1) + '. ' + m; }).join('\n');
                            }
                        } else if (action === 'delete') {
                            msg = '🗑️ 已删除记录「' + data.name + '」';
                        }
                    }
                    if (tool === 'wait') {
                        msg = '⏳ 已等待 ' + data.actual + ' 秒（请求 ' + data.seconds + ' 秒）';
                    }
                    if (tool === 'schedule') {
                        msg = data.message || '定时任务操作完成';
                    }
                    if (tool === 'search_chat') {
                        var results = data.results || [];
                        if (results.length === 0) {
                            msg = '🔍 搜索「' + (data.keywords || []).join(', ') + '」未找到匹配结果（搜索了 ' + data.sessions_searched + ' 个窗口）';
                        } else {
                            var sLines = [];
                            for (var si = 0; si < results.length; si++) {
                                var sr = results[si];
                                sLines.push('📌 [' + sr.session_id + '] ' + sr.title + '（' + sr.match_count + ' 处匹配）');
                                for (var mi = 0; mi < sr.matches.length; mi++) {
                                    var m = sr.matches[mi];
                                    var roleLabel = m.role === 'user' ? '👤' : (m.role === 'assistant' ? '🤖' : '⚙️');
                                    sLines.push('  ' + roleLabel + ' ' + (m.snippet || ''));
                                }
                            }
                            var roleFilter = data.role ? '，角色=' + data.role : '';
                            msg = '🔍 搜索「' + (data.keywords || []).join(', ') + '」（' + data.match_mode + '模式' + roleFilter + '）找到 ' + data.total_matches + ' 处匹配，涉及 ' + data.sessions_matched + '/' + data.sessions_searched + ' 个窗口：\n\n' + sLines.join('\n');
                        }
                    }
                    if (tool === 'recent_questions') {
                        var qList = data.questions || [];
                        var kwLabel = '';
                        if (data.keyword) {
                            kwLabel = '，关键字: 「' + data.keyword + '」' + (data.regex ? '(正则)' : '');
                        }
                        if (qList.length === 0) {
                            msg = '🔍 近期没有找到有效的用户问题（共搜索 ' + data.sessions_searched + ' 个窗口，过滤噪音: ' + data.filter_noise + kwLabel + '）';
                        } else {
                            var qLines = [];
                            for (var qi = 0; qi < qList.length; qi++) {
                                var q = qList[qi];
                                qLines.push((qi+1) + '. [' + q.session_id + '] ' + q.session_title + '\n   ' + (q.content || '').substring(0, 300));
                            }
                            var pageMsg = '';
                            if (data.has_more) { pageMsg = '\n\n👉 还有更多，使用 offset=' + data.next_offset + ' 查看下一页'; }
                            msg = '🔍 近期 ' + data.returned + ' 条用户问题（共 ' + data.total_found + ' 条，过滤噪音: ' + data.filter_noise + kwLabel + '）：\n\n' + qLines.join('\n\n') + pageMsg;
                        }
                    }

                    if (tool === 'query_answers') {
                        var aList = data.results || [];
                        var kwLabel2 = '';
                        if (data.keyword) {
                            kwLabel2 = '，关键字: 「' + data.keyword + '」' + (data.regex ? '(正则)' : '');
                        }
                        if (aList.length === 0) {
                            msg = '🔍 未找到匹配「' + data.keyword + '」的问答记录' + kwLabel2;
                        } else {
                            var aLines = [];
                            for (var ai = 0; ai < aList.length; ai++) {
                                var a = aList[ai];
                                var qText = a.question ? '\n   📝 问: ' + (a.question || '').substring(0, 200) : '';
                                var aText = (a.answer || '').substring(0, 500);
                                aLines.push((ai+1) + '. [' + a.session_id + '] ' + a.session_title + qText + '\n   💬 答: ' + aText);
                            }
                            var aPageMsg = '';
                            if (data.has_more) { aPageMsg = '\n\n👉 还有更多，使用 offset=' + data.next_offset + ' 查看下一页'; }
                            msg = '🔍 查询到 ' + data.returned + ' 条问答（共 ' + data.total_found + ' 条' + kwLabel2 + '）：\n\n' + aLines.join('\n\n') + aPageMsg;
                        }
                    }

                    if (tool === 'chat_context') {
                        var cAction = data.action || 'read';
                        if (cAction === 'read') {
                            var cResults = data.results || [];
                            var cLines = [];
                            for (var ci = 0; ci < cResults.length; ci++) {
                                var cr = cResults[ci];
                                cLines.push('📌 [' + cr.session_id + '] ' + cr.title + '（' + cr.count + ' 条消息）');
                                for (var cj = 0; cj < cr.messages.length; cj++) {
                                    var cm = cr.messages[cj];
                                    var cLabel = cm.role === 'user' ? '👤' : (cm.role === 'assistant' ? '🤖' : '⚙️');
                                    cLines.push('  ' + cLabel + ' [' + cm.id + '] ' + (cm.content || '').substring(0, 200));
                                }
                            }
                            msg = '📋 读取 ' + data.sessions + ' 个窗口的上下文：\n\n' + cLines.join('\n');
                        } else if (cAction === 'insert' || cAction === 'append') {
                            var iResults = data.results || [];
                            var iLines = [];
                            for (var ii = 0; ii < iResults.length; ii++) {
                                var ir = iResults[ii];
                                iLines.push('✅ [' + ir.session_id + '] 插入了 ' + ir.count + ' 条消息');
                            }
                            msg = '✅ 向 ' + data.sessions + ' 个窗口插入了消息：\n' + iLines.join('\n');
                        } else if (cAction === 'update') {
                            msg = '✅ 已更新消息 [id=' + data.message_id + ']，影响 ' + data.updated + ' 行';
                        } else if (cAction === 'delete') {
                            msg = '🗑️ 已删除：' + (typeof data.deleted === 'string' ? data.deleted : (data.deleted + ' 条消息'));
                        }
                    }
                    if (tool === 'chat_summary') {
                        var sumAction = data.action || 'generate';
                        if (sumAction === 'generate') {
                            var gResults = data.results || [];
                            var gLines = [];
                            for (var gi = 0; gi < gResults.length; gi++) {
                                var gr = gResults[gi];
                                gLines.push('📌 [' + gr.session_id + '] ' + gr.title + '（模型: ' + gr.model_id + '）');
                                gLines.push('  消息数: ' + gr.total_messages + '（用户 ' + gr.user_messages + ' / 助手 ' + gr.assistant_messages + '）');
                                if (gr.existing_summary) {
                                    var es = gr.existing_summary;
                                    gLines.push('  已有摘要: ' + (es.summary || es).substring(0, 150) + '...');
                                } else {
                                    gLines.push('  已有摘要: 无');
                                }
                                for (var gj = 0; gj < gr.messages.length; gj++) {
                                    var gm = gr.messages[gj];
                                    var gLabel = gm.role === 'user' ? '👤' : (gm.role === 'assistant' ? '🤖' : '⚙️');
                                    gLines.push('  ' + gLabel + ' ' + (gm.content || '').substring(0, 300));
                                }
                            }
                            msg = '📝 获取 ' + data.sessions + ' 个窗口的对话内容（供生成摘要）：\n\n' + gLines.join('\n') + '\n\n💡 提示: ' + (data.hint || '');
                        } else if (sumAction === 'save') {
                            var sResults = data.results || [];
                            msg = '✅ 已保存 ' + data.saved_count + ' 个窗口的摘要';
                        } else if (sumAction === 'read') {
                            var rResults = data.results || [];
                            var rLines = [];
                            for (var ri = 0; ri < rResults.length; ri++) {
                                var rr = rResults[ri];
                                if (rr.summary) {
                                    rLines.push('📌 [' + rr.session_id + '] ' + (rr.title || '') + '\n' + rr.summary);
                                } else {
                                    rLines.push('📌 [' + rr.session_id + '] 无摘要');
                                }
                            }
                            msg = '📋 已保存的摘要：\n\n' + rLines.join('\n\n---\n\n');
                        } else if (sumAction === 'list') {
                            var lSummaries = data.summaries || [];
                            if (lSummaries.length === 0) {
                                msg = '📝 暂无已保存的摘要';
                            } else {
                                var lLines = [];
                                for (var li = 0; li < lSummaries.length; li++) {
                                    var ls = lSummaries[li];
                                    lLines.push((li+1) + '. [' + ls.session_id + '] ' + ls.title + '：' + ls.summary_preview + '...');
                                }
                                msg = '📝 已保存的摘要（共 ' + data.count + ' 条）：\n' + lLines.join('\n');
                            }
                        } else if (sumAction === 'delete') {
                            msg = '🗑️ 已删除 ' + data.deleted + ' 个摘要';
                        }
                    }
                    if (tool === 'task_list') {
                        msg = data.message || '任务清单操作完成';
                        // Build rich HTML if we have list data
                        if (data.list || (data.lists && data.lists.length > 0)) {
                            var html = self._renderTaskListHtml(data);
                            if (html) {
                                return { success: true, message: msg, html: html, tool: tool, data: data };
                            }
                        }
                    }
                    if (tool === 'monitor') {
                        msg = data.message || '监控操作完成';
                    }
                    if (tool === 'diff_preview') {
                        if (data.diff) {
                            msg = '📝 Git 差异' + (data.staged ? '（暂存区）' : '（工作区）') + (data.file ? '｜文件: ' + data.file : '') + '\n' +
                                  '变更统计: ' + data.stats + '\n\n' + data.diff;
                        } else {
                            msg = '✅ 没有未提交的变更' + (data.staged ? '（暂存区干净）' : '（工作区干净）');
                        }
                    }
                    if (tool === 'git_log') {
                        var commits = data.commits || [];
                        if (commits.length === 0) {
                            msg = '📝 没有提交记录';
                        } else {
                            msg = '📝 Git 提交历史（最近 ' + commits.length + ' 条）：\n\n' + data.formatted;
                        }
                    }
                    if (tool === 'code_outline') {
                        var outlines = data.outlines || [];
                        if (outlines.length === 0) {
                            msg = '📋 未能提取代码结构';
                        } else {
                            msg = data.formatted || '📋 代码结构分析完成';
                        }
                    }
                    if (tool === 'move_file') {
                        var mResults = data.results || [];
                        var mLines = [];
                        for (var mi = 0; mi < mResults.length; mi++) {
                            var mr = mResults[mi];
                            if (mr.ok) {
                                mLines.push('  ✅ ' + mr.src + ' → ' + mr.dst);
                            } else {
                                mLines.push('  ❌ ' + mr.src + ' → ' + (mr.error || '失败'));
                            }
                        }
                        msg = '📦 移动完成：' + data.ok_count + '/' + data.total + ' 成功\n' + mLines.join('\n');
                    }
                    if (tool === 'switch_port') {
                        msg = data.message || '端口切换完成';
                    }
                    // ===== 生图/生视频完成：自动上 Kite 画布节点 =====
                    if (data && data.ok) {
                        var canvasApi = (typeof window !== 'undefined' && window.KiteCanvas) ? window.KiteCanvas : null;
                        // 图片（文生图/图生图）
                        if (tool === 'image_gen' && canvasApi && canvasApi.addImageNode) {
                            var imgUrl = data.url || (data.result && data.result.url) || (data.data && data.data.url) || '';
                            if (imgUrl) {
                                try {
                                    canvasApi.addImageNode({
                                        url: imgUrl,
                                        prompt: (payload && (payload.prompt || payload.desc)) || '',
                                        connectToChat: payload._chat_id || self.currentChatId || null
                                    });
                                } catch (e) { /* 画布异常不影响主流程 */ }
                            }
                        }
                        // 3D 模型：自动加载到工作台查看器
                        if (tool === 'model_3d_gen') {
                            var _m3d = data.model_url || data.url || (data.result && (data.result.model_url || data.result.url)) || (data.data && data.data.url) || '';
                            if (_m3d && window.WB3DViewer) {
                                try { window.WB3DViewer.load(_m3d); } catch (e) { /* 查看器异常不影响主流程 */ }
                            }
                        }
                        // 视频（文生视频）
                        if (tool === 'video_gen' && canvasApi && canvasApi.addVideoNode) {
                            var vArr = data.videos || (data.result && data.result.videos) || [];
                            if (vArr && vArr.length) {
                                for (var _vi = 0; _vi < vArr.length; _vi++) {
                                    try {
                                        canvasApi.addVideoNode({
                                            url: vArr[_vi].url || vArr[_vi],
                                            prompt: (payload && payload.prompt) || '',
                                            connectToChat: payload._chat_id || self.currentChatId || null
                                        });
                                    } catch (e2) { /* 忽略 */ }
                                }
                            }
                        }
                    }
                    // ===== 内置浏览器：截图回读并内嵌展示（file 动作读 base64 → data URL） =====
                    if (tool === 'browser_control') {
                        var _shot = data.screenshot || '';
                        var _shotErr = data.shot_error || '';
                        var _bUrl = data.url || '';
                        var _bTitle = data.title || '';
                        var _buildShotHtml = function (_b64) {
                            var _h = '';
                            if (_bUrl) _h += '<div class="tool-bc-meta" style="margin-bottom:6px;font-size:12px;opacity:.75;">🌐 ' + self.escapeHtml(_bTitle) + ' — ' + self.escapeHtml(_bUrl) + '</div>';
                            if (_b64) {
                                _h += '<img src="data:image/png;base64,' + _b64 + '" style="max-width:100%;border-radius:6px;border:1px solid rgba(128,128,128,.35);display:block;" alt="页面截图">';
                            } else if (_shotErr) {
                                _h += '<div style="color:#e8a13a;">⚠️ 截图失败：' + self.escapeHtml(_shotErr) + '</div>';
                            }
                            return _h;
                        };
                        if (_shot) {
                            return fetch('/api/tools/browser_control', {
                                method: 'POST',
                                headers: { 'Content-Type': 'application/json' },
                                body: JSON.stringify({ action: 'file', path: _shot, _chat_id: payload._chat_id })
                            }).then(function (r) { return r.json(); }).then(function (_d) {
                                return {
                                    success: true,
                                    message: (_bTitle ? _bTitle + ' — ' : '') + _bUrl,
                                    html: _buildShotHtml((_d && _d.b64) || ''),
                                    tool: tool,
                                    data: data
                                };
                            }).catch(function () {
                                // file 回读失败时降级为纯文本，不让整条结果报错
                                return { success: true, message: (_bTitle ? _bTitle + ' — ' : '') + _bUrl, tool: tool, data: data };
                            });
                        }
                        // 无截图的动作（content/eval/tabs/close 等）
                        var _bcMsg = data.message || '';
                        if (data.text) _bcMsg = (_bTitle ? _bTitle + ' — ' : '') + _bUrl + '\n\n' + data.text;
                        if (data.tabs) {
                            var _tLines = [];
                            for (var _ti = 0; _ti < data.tabs.length; _ti++) _tLines.push((_ti + 1) + '. ' + data.tabs[_ti].title + ' — ' + data.tabs[_ti].url);
                            _bcMsg = '已打开 ' + data.tabs.length + ' 个标签页：\n' + _tLines.join('\n');
                        }
                        if (data.result !== undefined) _bcMsg = String(data.result);
                        msg = _bcMsg || (_bTitle ? _bTitle + ' — ' : '') + _bUrl;
                        // ===== 浏览器面板：tabs / close 等动作以卡片形式展示当前标签状态 =====
                        // ===== 帖子跟踪：track_save / track_note 结果卡片 =====
                        if (data.record) {
                            var _tk = '<div class="tool-bc-panel" style="border:1px solid rgba(128,128,128,.3);border-radius:8px;padding:10px;margin-top:4px;">';
                            _tk += '<div style="font-weight:600;font-size:13px;margin-bottom:6px;">📌 已沉淀长期跟踪记录</div>';
                            _tk += '<div style="font-size:12px;opacity:.85;">记录文件：' + self.escapeHtml(String(data.record).split(/[\\\\/]/).pop()) + '</div>';
                            if (_bUrl) _tk += '<div style="font-size:12px;opacity:.75;">URL：' + self.escapeHtml(_bUrl) + '</div>';
                            if (data.title) _tk += '<div style="font-size:12px;opacity:.75;">标题：' + self.escapeHtml(data.title) + '</div>';
                            _tk += '<div style="font-size:12px;opacity:.6;margin-top:4px;">后续对话可通过 project_record 读取该记录，对比帖子变化。</div></div>';
                            return { success: true, message: msg, html: _tk, tool: tool, data: data };
                        }
                        if (data.tabs) {
                            var _panel = '<div class="tool-bc-panel" style="border:1px solid rgba(128,128,128,.3);border-radius:8px;padding:10px;margin-top:4px;">';
                            _panel += '<div style="font-weight:600;font-size:13px;margin-bottom:6px;">🖥️ 内置浏览器 · ' + data.tabs.length + ' 个标签页</div>';
                            for (var _pj = 0; _pj < data.tabs.length; _pj++) {
                                var _t = data.tabs[_pj];
                                _panel += '<div style="font-size:12px;padding:4px 6px;border-radius:5px;' + (_t.active ? 'background:rgba(80,150,255,.15);font-weight:600;' : 'opacity:.8;') + '">'
                                    + (_t.active ? '📍 ' : '　 ') + (_pj + 1) + '. ' + self.escapeHtml(_t.title || '(无标题)')
                                    + '<br><span style="opacity:.7;margin-left:1.4em;">' + self.escapeHtml(_t.url) + '</span></div>';
                            }
                            _panel += '</div>';
                            return { success: true, message: msg, html: _panel, tool: tool, data: data };
                        }
                    }
                    return { success: true, message: msg, tool: tool, data: data };
                }
                return { success: false, message: (data && data.error) ? (label + '失败：' + data.error) : (label + '失败'), tool: tool, data: data || {} };
            }).catch(function(err) {
                clearTimeout(_timer);
                if (err && err.name === 'AbortError') {
                    return { success: false, message: label + '执行超过 ' + Math.round(_timeoutMs / 60000) + ' 分钟未返回，前端已断开等待（后端可能仍在执行）。建议把大任务拆小分步推进。', tool: tool };
                }
                return { success: false, message: label + '请求失败：' + err.message, tool: tool };
            });
        },

        // ===== 判断是否为终止型工具（调用后结束循环） =====
        isTerminal: function(name) {
            return name === 'task_complete';
        },

        // ===== 默认展开的工具白名单 =====
        // 只有此列表中的工具渲染时自动展开，其余默认折叠
        // task_complete 始终不可折叠（走单独渲染路径），无需列入
        _defaultExpanded: {
            'ask_user': true,
            'task_list': true,
            'browser_control': true
        },

        // ===== 工具显示名称映射 =====
        _toolLabels: {
            'task_complete': '任务结束',
            'read_file': '读取文件',
            'write_file': '写入文件',
            'run_code': '运行代码',
            'read_lines': '按行读取',
            'ask_user': '询问用户',
            'net': '联网',
            'git_save': 'Git保存',
            'project_record': '项目记录',
            'chat_manage': '对话管理',
            'wait': '等待',
            'schedule': '定时任务',
            'search_chat': '搜索对话',
            'recent_questions': '近期问题',
            'query_answers': '查询答案',
            'chat_context': '上下文管理',
            'chat_summary': '对话摘要',
            'monitor': '监控队列',
            'task_list': '任务清单',
            'replace_text': '替换文本',
            'tree_dir': '目录树',
            'list_dir': '列出目录',
            'find_files': '查找文件',
            'search_in_files': '搜索内容',
            'file_info': '文件信息',
            'diff_preview': '差异预览',
            'git_log': '提交历史',
            'code_outline': '代码结构',
            'move_file': '移动文件',
                        'send_email': '发送邮件',
            'regex_search': '正则搜索',
            'code_search': '代码检索',
            'work_order': '工单清单',
            'switch_port': '切换端口',
            'switch_tool_category': '切换分类',
            'browser_control': '内置浏览器',
            'get_tool_result': '取回存档',
            'long_plan': '长程计划',
            'plan_batch': '计划分批',
            'dispatch_swarm': '蜂群调度',
            'edit_file': '编辑文件',
            'append_file': '追加文件',
            'delete_file': '删除文件',
            'web_search': '网页搜索',
            'http_request': '网络请求',
            'unknown': '未知工具'
        },

        _toolLabel: function(name) {
            return this._toolLabels[name] || ('工具·' + name);
        },
});

;

/* ==== tools-06-card-render.js ==== */
﻿// ==== 拆分自 tools.js：工具图标映射（折叠态左侧显示，区分工具类型）_渲染统一工具卡片_task_lis_HTML 转义_加载出口限额配置_工具结果出口限额_递归截断对象内超_工具选择变更回调 ====
Object.assign(Tools, {
        // ===== 工具图标映射（折叠态左侧显示，区分工具类型） =====
        _toolIcons: {
            'task_complete': '🏁',
            'read_file': '📄',
            'write_file': '✏️',
            'run_code': '▶️',
            'read_lines': '📏',
            'ask_user': '❓',
            'net': '🌐',
            'git_save': '📦',
            'project_record': '📝',
            'chat_manage': '💬',
            'wait': '⏳',
            'schedule': '🔁',
            'search_chat': '🔍',
            'recent_questions': '🔎',
            'query_answers': '💡',
            'chat_context': '📋',
            'chat_summary': '📝',
            'monitor': '🛡️',
            'task_list': '📋',
            'replace_text': '🔄',
            'tree_dir': '🌳',
            'list_dir': '📂',
            'find_files': '🔍',
            'search_in_files': '🔎',
            'file_info': '📊',
            'diff_preview': '📝',
            'git_log': '📋',
            'code_outline': '🗂️',
            'move_file': '📦',
            'send_email': '📧',
            'regex_search': '🔍',
            'work_order': '📋',
            'switch_port': '🔌'
        },

        _toolIcon: function(name) {
            return this._toolIcons[name] || '🔧';
        },

        // ===== 【2026-11-23 新增】read_file/read_lines 工具卡：把 path 参数渲染成可点击链接 =====
        // 点击 → 复用文件树的 _openTextPreview（文本走工作台多标签查看器 WBFileViewer；图片/视频走对应查看器）
        _PATH_TOOLS: { 'read_file': 1, 'read_lines': 1, 'write_file': 1 },
        _pathLinkHtml: function(name, args) {
            if (!this._PATH_TOOLS[name]) return '';
            var p = args && args.path ? String(args.path) : '';
            if (!p) return '';
            var fname = p.split(/[\\/]/).pop() || p;
            return '<div class="tool-wrap__section tool-path-link-section">' +
                '<span class="tool-path-link" data-ftpath="' + this.escapeHtml(p) + '" ' +
                    'title="点击在工作区查看器中打开该文件">' +
                    '📂 在工作区查看：' + this.escapeHtml(fname) + '</span>' +
                '</div>';
        },
        // 事件委托：点击 .tool-path-link → 打开文件（文档级一次性绑定）
        bindPathLinkClicks: function() {
            if (this._pathLinkBound) return;
            this._pathLinkBound = true;
            var self = this;
            document.addEventListener('click', function(e) {
                var el = e.target.closest('.tool-path-link');
                if (!el) return;
                e.stopPropagation();
                var p = el.getAttribute('data-ftpath');
                if (!p) return;
                var fname = p.split(/[\\/]/).pop() || p;
                var ft = (window.App && App.FileTree) || window.FileTree;
                try {
                    /* 【2026-11-23 多对话】按点击所在聊天框路由工作台抽屉（viewer 三参 hostBox），
                       文本文件直开工作台；非文本(图/视频)仍走 _openTextPreview 原路 */
                    var box = null;
                    try { box = el.closest('.chatbox, .chat-box, .chat-node'); } catch (e0) {}
                    var isText = !(ft && typeof ft._isTextFile === 'function') || ft._isTextFile(fname);
                    if (isText && window.WBFileViewer && typeof window.WBFileViewer.open === 'function') {
                        window.WBFileViewer.open(p, fname, box); return;
                    }
                    if (ft && typeof ft._openTextPreview === 'function') {
                        if (ft._isTextFile && ft._isTextFile(fname)) { ft._openTextPreview(p, fname); return; }
                    }
                    if (window.WBFileViewer && typeof window.WBFileViewer.open === 'function') { window.WBFileViewer.open(p, fname, box); return; }
                } catch (err) { console.debug('[tool-path-link] 主查看器打开失败，走回退：', err); }
                // 非文本或查看器不可用 → 打开文件树面板定位到所在目录
                try {
                    if (ft && typeof ft.openFileTreePanel === 'function') {
                        ft.openFileTreePanel('', '');
                        if (typeof ft._navigate === 'function') {
                            var dir = p.replace(/[\\/][^\\/]+$/, '') || p;
                            setTimeout(function() { ft._navigate(dir); }, 200);
                        }
                    }
                } catch (err2) { console.debug('[tool-path-link] 文件树定位回退也失败：', err2); }
            });
        },

        // ===== 渲染"执行中"占位卡片（工具调用瞬间立即显示，完成后原地替换为结果卡） =====
        renderPendingCard: function(name, args) {
            var toolIcon = this._toolIcon(name);
            var label = this._toolLabel(name);
            // 【修复】工具名模型可控：esc 后再进 class/data-tool（防 attribute/class 注入）
            return '<div class="tool-wrap tool-wrap--running tool-wrap--' + this.escapeHtml(name) + '" data-tool="' + this.escapeHtml(name) + '" data-pending="1">' +
                '<div class="tool-wrap__header">' +
                    '<span class="tool-wrap__icon">' + toolIcon + '</span>' +
                    '<span class="tool-wrap__name">' + this.escapeHtml(label) + '</span>' +
                    '<span class="tool-wrap__status tool-wrap__progress" style="color:#5b8cff;">⏳ 执行中…</span>' +
                '</div>' +
                '<div style="padding:6px 12px 8px;font-size:12px;opacity:.65;">正在执行，结果返回后本卡片自动更新…</div>' +
            '</div>';
        },

        // ===== 渲染统一工具卡片（可折叠：调用+结果合为一张卡） =====
        // CSS 类名结构（BEM）：
        //   .tool-wrap              基类（统一样式）
        //   .tool-wrap--success     成功变体（绿色左边框）
        //   .tool-wrap--fail        失败变体（红色左边框）
        //   .tool-wrap--collapsed    折叠状态
        //   .tool-wrap--{toolName}   按工具名单独覆盖（个别工具特殊样式）
        // ===== 提取工具结果的"一句话简述"（AI 返回的简短中文描述，头部可见） =====
        // 取 message 的第一个非空行，去掉常见标记前缀，截前 60 字；失败/无内容时返回空串
        _briefOf: function(result) {
            try {
                if (!result) return '';
                var m = (result.message != null) ? String(result.message) : (result.error != null ? String(result.error) : '');
                if (!m) return '';
                // 取第一个非空行（跳过 ``` 代码围栏行）
                var line = '';
                var lines = m.split(/\r?\n/);
                for (var i = 0; i < lines.length; i++) {
                    var l = lines[i].trim();
                    if (l && !/^```/.test(l)) { line = l; break; }
                }
                if (!line) return '';
                // 去掉常见标记前缀（存档标记/截断提示/emoji 状态符保留图标但去掉重复括注）
                line = line.replace(/^\[存档#\d+\]\s*/, '').replace(/^✅\s*任务完成[:：]?\s*/, '✅ ');
                if (line.length > 60) line = line.slice(0, 60) + '…';
                return line;
            } catch (e) { return ''; }
        },

        renderToolCard: function(name, args, result) {
            var toolIcon = this._toolIcon(name);
            var statusIcon = result.success ? '✅' : '❌';
            var label = this._toolLabel(name);
            var status = result.success ? '成功' : '失败';
            // 如果有 scope 且不是默认值，附加显示
            // 【P2#88 修复 2026-12-04 bravo】result.scope 来自模型返回（task_complete 可传任意字符串），
            // 原裸拼进 status 再进 innerHTML = 存储型 XSS（随历史持久化）。先转义再拼。
            if (result.scope && result.scope !== '当前任务') {
                status += ' · ' + this.escapeHtml(String(result.scope));
            }

            // 参数区
            var argsHtml = '';
            for (var k in args) {
                if (args.hasOwnProperty(k)) {
                    argsHtml += '<div class="tool-wrap__arg">' +
                        '<span class="tool-wrap__arg-key">' + this.escapeHtml(k) + '</span>' +
                        '<span class="tool-wrap__arg-sep">: </span>' +
                        '<span class="tool-wrap__arg-val">' + this.escapeHtml(String(args[k])) + '</span>' +  // 入参刻意原文转义（展示 AI 传入的原始参数，不做 md 解析）
                        '</div>';
                }
            }

            // 类名：基类 + 状态变体 + 工具名变体
            // task_complete 不可折叠（消息必须始终可见）
            // 默认折叠：只有 _defaultExpanded 白名单中的工具才自动展开
            var isTerminal = this.isTerminal(name);
            // AI 返回的一句话简述（头部常驻可见，与对话内工具返回描述一致）
            var brief = this._briefOf(result);
            // 悬停 title 存原文全文（截断前），便于看完整描述
            var fullBrief = '';
            try {
                if (result) {
                    fullBrief = (result.message != null) ? String(result.message) : (result.error != null ? String(result.error) : '');
                }
            } catch (e) { fullBrief = ''; }
            // 【修复】工具名模型可控：esc 后再进 class（防 class 注入）
            var cls = 'tool-wrap tool-wrap--' + (result.success ? 'success' : 'fail') + ' tool-wrap--' + this.escapeHtml(name);
            if (isTerminal) cls += ' tool-wrap--nocollapse';
            if (!isTerminal && !this._defaultExpanded[name]) cls += ' tool-wrap--collapsed';

            return '<div class="' + cls + '" data-tool="' + this.escapeHtml(name) + '">' +
                // 头部（始终可见，点击折叠/展开——但 task_complete 不可折叠）
                '<div class="tool-wrap__header">' +
                    '<span class="tool-wrap__icon">' + toolIcon + '</span>' +
                    '<span class="tool-wrap__name">' + this.escapeHtml(label) + '</span>' +
                    '<span class="tool-wrap__status">' + status + '</span>' +
                    (brief ? '<span class="tool-wrap__brief" title="' + this.escapeHtml(fullBrief || brief) + '">' + (window.ZFMD ? ZFMD.inline(brief, { breaks: false }) : this.escapeHtml(brief)) + '</span>' : '') +
                    '<span class="tool-wrap__status-icon">' + statusIcon + '</span>' +
                    (isTerminal ? '' : '<span class="tool-wrap__toggle">▾</span>') +
                '</div>' +
                // 正文（可折叠）
                '<div class="tool-wrap__body">' +
                    (argsHtml ? '<div class="tool-wrap__section"><div class="tool-wrap__section-label">参数</div>' + argsHtml + '</div>' : '') +
                    '<div class="tool-wrap__section"><div class="tool-wrap__section-label">结果</div>' +
                        '<div class="tool-wrap__result">' + this._safeResultHtml(result) + '</div>' +
                    '</div>' +
                    // 【文件路径可点击】read_file/read_lines 等工具的 path 参数 → 点击直接在工作区文件树打开该文件
                    (typeof this._pathLinkHtml === 'function' ? this._pathLinkHtml(name, args) : '') +
                '</div>' +
            '</div>';
        },

        // 【S-05 审计第④处修复 2026-12-03】result.html 出口统一净化：此前零净化直插 innerHTML，
        // 上游含 browser_control content 动作抓取的外部网页原文（完全不可信，存储型 XSS 入口）。
        // keepStyle 保第一方模板 inline style；事件属性/脚本标签/危险协议由 ZFMD 白名单拦截
        // （DOMPurify 主路径 + 纯 JS 重建兜底，见 md-render.js）。
        // ZFMD 缺席时退化为纯文本转义，绝不未经净化直插。
        _safeResultHtml: function (result) {
            if (!result || !result.html) {
                return (window.ZFMD ? ZFMD.render(result ? result.message : '', { wrap: 'zfmd', media: true, tags: 'rich' }) : this.escapeHtml(result ? result.message : ''));
            }
            if (window.ZFMD && typeof ZFMD.sanitizeHtml === 'function') {
                return ZFMD.sanitizeHtml(result.html, { keepStyle: true });
            }
            return this.escapeHtml(result.message);
        },

        // ===== task_list 富文本渲染 =====
        _renderTaskListHtml: function(data) {
            var statusIcons = {
                'pending': '☐',
                'in_progress': '⟳️',
                'completed': '✅',
                'skipped': '⏭️'
            };
            var statusNames = {
                'pending': '待处理',
                'in_progress': '进行中',
                'completed': '已完成',
                'skipped': '已跳过'
            };

            // Single list mode (create/update/add/delete/show with id)
            var lists = data.lists || (data.list ? [data.list] : []);
            if (!lists.length) return '';

            // If show without id -> overview mode
            var isOverview = !data.id && data.action === 'show' && lists.length > 1;

            if (isOverview) {
                var ovHtml = '<div class="tl-overview">';
                for (var oi = 0; oi < lists.length; oi++) {
                    var tl = lists[oi];
                    var total = tl.tasks.length;
                    var done = 0;
                    for (var ti = 0; ti < tl.tasks.length; ti++) {
                        if (tl.tasks[ti].status === 'completed') done++;
                    }
                    var pct = total > 0 ? Math.round(done / total * 100) : 0;
                    var allDone = done === total && total > 0;
                    ovHtml += '<div class="tl-overview-item">' +
                        '<span class="tl-overview-id">' + this.escapeHtml(tl.id) + '</span>' +
                        '<span class="tl-overview-title">' + this.escapeHtml(tl.title) + '</span>' +
                        '<span class="tl-overview-progress' + (allDone ? ' tl-all-done' : '') + '">' + done + '/' + total + ' (' + pct + '%)</span>' +
                        '</div>';
                }
                ovHtml += '</div>';
                return ovHtml;
            }

            // Single list detail mode
            var tl = lists[0];
            var total = tl.tasks.length;
            var completed = 0, skipped = 0, inProgress = 0, pending = 0;
            for (var i = 0; i < tl.tasks.length; i++) {
                var s = tl.tasks[i].status;
                if (s === 'completed') completed++;
                else if (s === 'skipped') skipped++;
                else if (s === 'in_progress') inProgress++;
                else pending++;
            }
            var pct = total > 0 ? Math.round(completed / total * 100) : 0;
            var allDone = completed === total && total > 0;

            var html = '<div class="tl-detail">';
            // Title
            html += '<div class="tl-title">📋 ' + this.escapeHtml(tl.title) + '</div>';

            // Progress bar
            html += '<div class="tl-progress-bar"><div class="tl-progress-fill' + (allDone ? ' tl-complete' : '') + '" style="width:' + pct + '%"></div></div>';

            // Stats row
            html += '<div class="tl-stats">';
            html += '<span class="tl-stat-item tl-stat-completed">✅ ' + completed + ' 完成</span>';
            if (inProgress > 0) html += '<span class="tl-stat-item tl-stat-progress">⟳️ ' + inProgress + ' 进行中</span>';
            if (pending > 0) html += '<span class="tl-stat-item tl-stat-pending">☐ ' + pending + ' 待处理</span>';
            if (skipped > 0) html += '<span class="tl-stat-item tl-stat-skipped">⏭️ ' + skipped + ' 跳过</span>';
            html += '</div>';

            // Task list
            html += '<ul class="tl-task-list">';
            for (var j = 0; j < tl.tasks.length; j++) {
                var t = tl.tasks[j];
                var icon = statusIcons[t.status] || '☐';
                // 【fix2#89】t.status/t.id 为模型可控字段，属性/文本上下文统一转义（同 t.title/t.detail 口径）
                html += '<li class="tl-task-item tl-status-' + this.escapeHtml(String(t.status == null ? '' : t.status)) + '">' +
                    '<span class="tl-task-id">#' + this.escapeHtml(String(t.id == null ? '' : t.id)) + '</span>' +
                    '<span class="tl-task-icon">' + icon + '</span>' +
                    '<div class="tl-task-content"><div class="tl-task-title">' + this.escapeHtml(t.title) + '</div>';
                if (t.detail) {
                    html += '<div class="tl-task-detail">→ ' + this.escapeHtml(t.detail) + '</div>';
                }
                html += '</div></li>';
            }
            html += '</ul>';

            html += '</div>';
            return html;
        },

        // ===== HTML 转义（统一走 ZFMD.escapeHtml 全站唯一实现，ZFMD 未加载时 DOM 兜底） =====
        escapeHtml: function(str) {
            if (window.ZFMD && ZFMD.escapeHtml) return ZFMD.escapeHtml(str);
            var div = document.createElement('div');
            div.textContent = str;
            return div.innerHTML;
        },

        // ===== 加载出口限额配置（server 端 private/tool_result_limits.json，GET /api/tool-result-limits） =====
        loadExitLimits: function() {
            var self = this;
            try {
                fetch('/api/tool-result-limits').then(function(r) { return r.json(); }).then(function(cfg) {
                    if (cfg && cfg.exit_limits && typeof cfg.exit_limits === 'object') {
                        var el = cfg.exit_limits;
                        if (el.enabled !== undefined) self.exitLimits.enabled = el.enabled !== false;
                        if (el.defaults && typeof el.defaults === 'object') {
                            for (var dk in el.defaults) {
                                if (Object.prototype.hasOwnProperty.call(el.defaults, dk)) {
                                    self.exitLimits.defaults[dk] = el.defaults[dk];
                                }
                            }
                        }
                        if (el.tools && typeof el.tools === 'object') self.exitLimits.tools = el.tools;
                        if (Array.isArray(el._exempt)) {
                            // 合并而非覆盖，且找回/终止型工具强制保底：
                            // 若配置漏掉 get_tool_result，取回的原文会被二次截断，
                            // 诱发「取回→截断→再取回」死循环（历史 keepRecent=3 事故的变体）
                            var mustKeep = ['get_tool_result', 'task_complete', 'ask_user'];
                            var merged = [];
                            for (var ei = 0; ei < el._exempt.length; ei++) {
                                if (merged.indexOf(el._exempt[ei]) < 0) merged.push(el._exempt[ei]);
                            }
                            for (var mi = 0; mi < mustKeep.length; mi++) {
                                if (merged.indexOf(mustKeep[mi]) < 0) merged.push(mustKeep[mi]);
                            }
                            self.exitLimits._exempt = merged;
                        }
                        self.exitLimits._loaded = true;
                    }
                }).catch(function() { /* 读失败保持默认 */ });
            } catch (e) { /* ignore */ }
        },

        // ===== 工具结果出口限额：进入上下文前检查+截断（源头拦截） =====
        // 超长结果：原文归档（get_tool_result 可找回）-> message 首尾截断 -> data 冗余字段同步截断
        capResult: function(toolName, result) {
            var self = this;
            try {
                if (!self.exitLimits || self.exitLimits.enabled === false) return result;
                if (!result || typeof result !== 'object') return result;
                // 豁免：找回型/终止型/配置型工具不截断（原文找回是兜底路径）
                var exempt = self.exitLimits._exempt || [];
                if (exempt.indexOf(toolName) >= 0) return result;

                // 限额：工具级配置优先，缺省用 defaults.max_chars
                var rule = self.exitLimits.tools && self.exitLimits.tools[toolName];
                var maxChars = parseInt(rule && rule.max_chars, 10);
                if (!maxChars || maxChars < 0) {
                    maxChars = parseInt(self.exitLimits.defaults && self.exitLimits.defaults.max_chars, 10) || 6000;
                }
                if (maxChars <= 0) return result; // 0 = 不限制

                // 总长检查（含 JSON 结构开销与 data 冗余）
                var msg = (result.message != null) ? String(result.message) : '';
                var total = 0;
                try { total = JSON.stringify(result).length; } catch (e) { total = msg.length; }
                if (total <= maxChars) return result; // 不超限，原样返回

                // 原文归档（get_tool_result 找回）
                var aid = 0;
                var chatId = self.currentChatId || '';
                if (chatId && self.toolResultArchive) {
                    var archive = self.toolResultArchive[chatId] || (self.toolResultArchive[chatId] = []);
                    self._archiveCounter = (self._archiveCounter || 0) + 1;
                    aid = self._archiveCounter;
                    archive.push({ id: aid, toolName: toolName, content: msg, archivedAt: Date.now() });
                    // maxKeep 上限安全阀：超出时丢弃最旧条目，防止存档无界增长
                    var _mk = parseInt(self.toolResultConfig && self.toolResultConfig.maxKeep, 10);
                    if (!isNaN(_mk) && _mk > 0 && archive.length > _mk) {
                        archive.splice(0, archive.length - _mk);
                    }
                }

                // 1) message 首尾截断（尾部常有 exit code / 错误信息，必须保留）
                if (msg.length > maxChars * 0.5) {
                    var headRatio = parseFloat(self.exitLimits.defaults && self.exitLimits.defaults.head_ratio) || 0.7;
                    var tailRatio = parseFloat(self.exitLimits.defaults && self.exitLimits.defaults.tail_ratio) || 0.3;
                    var headLen = Math.floor(maxChars * 0.5 * headRatio / (headRatio + tailRatio));
                    var tailLen = Math.floor(maxChars * 0.5 * tailRatio / (headRatio + tailRatio));
                    result.message = msg.slice(0, headLen)
                        + '\n\n[⚠️ 输出超长已截断：原始 ' + msg.length + ' 字符，保留头 ' + headLen + ' + 尾 ' + tailLen
                        + ' 字符' + (aid ? '，原文已存档 #' + aid + '（可用 get_tool_result 取回）' : '') + ']'
                        + '\n[💡 建议缩小范围重试：加 findstr/关键词过滤、指定行号、减小 max_chars/max_results 等参数]'
                        + '\n\n' + msg.slice(-tailLen);
                }

                // 2) data 内超长字符串字段同步截断（防 run_code 等 stdout/stderr 与 message 重复膨胀）
                if (result.data && typeof result.data === 'object') {
                    result.data = self._capDataFields(result.data, Math.floor(maxChars * 0.3), 0);
                }
                result._exitTruncated = { tool: toolName, originalTotal: total, limit: maxChars, archiveId: aid };
            } catch (e) { /* 拦截失败不影响工具结果 */ }
            return result;
        },

        // ===== 递归截断对象内超长字符串字段（供 capResult 使用） =====
        _capDataFields: function(node, maxField, depth) {
            var self = this;
            if (depth > 5 || maxField <= 0) return node;
            if (typeof node === 'string') {
                if (node.length > maxField) {
                    var fh = Math.floor(maxField * 0.7);
                    var ft = Math.floor(maxField * 0.3);
                    return node.slice(0, fh) + '\n[已截断' + node.length + '字符]' + node.slice(-ft);
                }
                return node;
            }
            if (Array.isArray(node)) {
                return node.map(function(x) { return self._capDataFields(x, maxField, depth + 1); });
            }
            if (node && typeof node === 'object') {
                var out = {};
                for (var k in node) {
                    if (Object.prototype.hasOwnProperty.call(node, k)) {
                        out[k] = self._capDataFields(node[k], maxField, depth + 1);
                    }
                }
                return out;
            }
            return node;
        },

        // ===== 工具选择变更回调（由 tools-settings.js 保存时调用） =====
        // 让工具启用/停用设置立即生效：清空各对话缓存的工具定义，
        // 并触发 UI 侧刷新（若存在 refreshToolDefinitions 接口）。
        onToolSelectionChanged: function(selectedArr) {
            var self = this;
            if (self._toolDefCache && typeof self._toolDefCache === 'object') {
                for (var k in self._toolDefCache) {
                    if (Object.prototype.hasOwnProperty.call(self._toolDefCache, k)) {
                        delete self._toolDefCache[k];
                    }
                }
            }
            // 触发全局刷新事件，供 app-agent.js 等监听（若已定义）
            if (typeof window.dispatchEvent === 'function') {
                try {
                    window.dispatchEvent(new CustomEvent('tools:selection-changed', {
                        detail: { tools: selectedArr || [] }
                    }));
                } catch (e) { /* ignore */ }
            }
        }
});

;
