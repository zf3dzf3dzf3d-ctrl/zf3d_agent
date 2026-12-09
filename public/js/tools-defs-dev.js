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
        "description": "统一文档读取（2026-12-05 文档攻坚新增，v6.2.2 三期演进）：PDF/Word(docx)/PPT(pptx)/Excel(xlsx)/EPUB/CSV/TXT/MD/JSON/HTML → 模型友好文本。PDF mode=llm 输出高质量 Markdown（pymupdf4llm：标题层级/表格转MD/页眉脚剔除，meta.toc 书签目录+扫描件检测）；mode=toc 只取书签目录；pages 支持分页（'1-5,8'）；EPUB 按 spine 章节读（pages='1-3' 选章、mode=outline 只出章节目录）；docx mode=outline 标题大纲；pptx mode=markdown；全格式 offset/limit 流式分块（续读用 meta.next_offset）；超 16000 字自动截断。",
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
              "description": "读取模式：full=全文（默认）、llm=PDF高质量Markdown（pymupdf4llm+TOC+扫描件检测）、toc=PDF只取书签目录、outline=docx标题大纲/epub章节目录、markdown=pptx转Markdown"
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
            "calc": {
              "type": "boolean",
              "description": "xlsx 公式链重算（2026-12-06 三期，formulas 引擎）：true 时逐格输出「计算值←=公式」，解决 python 生成的 xlsx 无缓存值读出空的问题"
            },

          "required": ["path"]
        }
      }
    },
    "doc_make": {
      "type": "function",
      "function": {
        "name": "doc_make",
        "description": "AI 文档生成四格式（2026-12-05 文档攻坚，v6.2.1 扩展）：fmt=docx 用 content 块数组（h1/h2/h3/p/bold/list/numlist/table/code/pagebreak）；fmt=xlsx 用 sheets=[{name,rows}] 首行自动加粗冻结；fmt=pptx 用 title+slides 语义块（2026-12-06 三期增强：{title,bullets,notes演讲备注} / {image:图片路径或URL} 整页图 / {table:二维数组} 整页表格 / {section:章节名} 过渡页）；fmt=pdf 用 title+content（pymupdf china-s 中文字体，自动换页换行，仅纯文本排版）。PPT 也可用 ppt_gen 工具。目标已存在默认加时间戳后缀不覆盖（overwrite=true 才覆盖）。返回绝对路径，可用 doc_read 读回校验。",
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
            "slides": {
              "type": "array",
              "description": "pptx 语义块数组（三期增强）：{\"title\":\"页标题\",\"bullets\":[\"要点1\",\"要点2\"],\"notes\":\"演讲备注\"} 或 {\"image\":\"图片绝对路径或https URL\"} 或 {\"table\":[[\"列A\",\"列B\"],[\"1\",\"2\"]]} 或 {\"section\":\"章节名\"}"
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
    "doc_transform": {
      "type": "function",
      "function": {
        "name": "doc_transform",
        "description": "PDF 合并/拆分（2026-12-06 文档三期）：action=merge 把多个 PDF 按顺序合并（paths 数组 + out 输出路径）；action=split 按页范围拆出子 PDF（ranges='1-3,7' 配 out 单文件，或 ranges={\"名称\":\"1-50\"} 配 out_dir 多文件）。自动防自覆盖（输出=输入拒绝）、路径安全守卫。返回 out 路径与页数。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "description": "merge=合并多个 PDF；split=按页范围拆分"
            },
            "paths": {
              "type": "array",
              "description": "merge：输入 PDF 路径数组（≥2 个，按顺序合并）"
            },
            "path": {
              "type": "string",
              "description": "split：源 PDF 路径"
            },
            "ranges": {
              "type": "string",
              "description": "split：页范围。字符串 '1-3,7'（配合 out 单文件）；或对象 {\"名称\":\"1-50\",\"第二部分\":\"51-\"}（配合 out_dir 多文件）"
            },
            "out": {
              "type": "string",
              "description": "输出路径（merge 必填；split 字符串 ranges 时必填）"
            },
            "out_dir": {
              "type": "string",
              "description": "split 对象 ranges 时的输出目录（省略则输出到源文件旁）"
            }
          },
          "required": ["action"]
        }
      }
    },
    "doc_fill": {
      "type": "function",
      "function": {
        "name": "doc_fill",
        "description": "docx 模板变量填充（2026-12-06 三期新增，docxtpl/Jinja2 邮件合并标准）：模板里写 {{变量名}} 占位符，vars 传键值对一次灌成正式文档；rows/tables 可把二维数组灌进文档表格（自动清模板占位行、按表头首格匹配表格）。适合合同/报告/通知类批量产出。配合 doc_make 先造模板。目标已存在默认加时间戳后缀（overwrite=true 才覆盖）。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "docx 模板路径（含 {{var}} 占位符与表格框架）"
            },
            "out": {
              "type": "string",
              "description": "输出 docx 路径（缺省=模板名-filled.docx）"
            },
            "vars": {
              "type": "object",
              "description": "变量键值对，如 {\"contract_no\":\"HT-001\",\"party_a\":\"朱峰科技\"}"
            },
            "rows": {
              "type": "array",
              "description": "简写：纯数据行二维数组灌进文档第一个表格（表头须已写在模板表格首行，勿重复传入）"
            },
            "tables": {
              "type": "object",
              "description": "具名表格：{\"表头关键词或序号\": [[数据行1],[数据行2]]}——纯数据行，表头已在模板表格首行"
            },
            "overwrite": {
              "type": "boolean",
              "description": "目标已存在时是否覆盖（默认 false=加时间戳后缀）"
            }
          },
          "required": ["path"]
        }
      }
    },
    "doc_export": {
      "type": "function",
      "function": {
        "name": "doc_export",
        "description": "Office 文档服务端真 PDF 导出（2026-12-06 三期新增）：docx/xlsx/pptx（含老格式 doc/xls/ppt）转 PDF 文件落盘。三级后端自动级联——LibreOffice headless（装了即最高保真）→ MS Office COM → 纯 Python 级联（pymupdf 排版，中文正常，always 可用；PDF 内嵌全量字体故体积偏大属已知取舍）。返回实际使用的 backend。与 /api/fs/office_pdf（HTML 前端打印）互补。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "源文档路径（docx/xlsx/pptx 及 doc/xls/ppt）"
            },
            "out": {
              "type": "string",
              "description": "输出 PDF 路径（缺省=源目录同名 .pdf）"
            }
          },
          "required": ["path"]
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
        "description": "智能代码检索（词法+符号混合，对标 ripgrep/Claude Code agentic grep/Aider repo map）：线程池并行扫描+三层进程内缓存（_mem/_sym/_map，mtime+size指纹，热查询毫秒级，零磁盘写点）；五种模式 mode=content 内容检索（结果按相关度score降序）/definition 精确定位定义行（def/class/function/import）/reference 找引用（自动排除定义行）/symbol 符号表聚合（按符号归组）/map 全仓结构地图（Aider repo map 精髓：ast 抽符号+跨文件引用图排序+预算裁剪，query 可空）。支持正则、大小写开关、扩展名过滤、上下文行、跳过垃圾目录。比 search_in_files 强在：缓存加速、找定义/引用一次到位、相关度排序、符号级导航。",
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
              "description": "content=内容检索(默认,带score排序)；definition=只找定义行(def/class/function)；reference=只找引用(排除定义行)；symbol=符号表聚合视图；map=Aider精髓repo map(全仓符号依赖图+入度加权排序,token预算裁剪)"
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
    "edit_history": {
      "type": "function",
      "function": {
        "name": "edit_history",
        "description": "编辑历史查询（只读）：查某文件被 replace_text/edit_symbol 等编辑工具改过的历史记录（时间戳+备份路径），数据源为编辑日志（二期 U 只增日志）。用途：连续编辑后自检改了几轮；undo_last 前先确认回滚目标与备份存在，防盲撤销；多窗协作时审计同文件被改过几轮。纯只读，绝不写日志/改文件/执行撤销。",
        "parameters": {
          "type": "object",
          "properties": {
            "path": {
              "type": "string",
              "description": "要查编辑历史的文件路径（与 paths 二选一）"
            },
            "paths": {
              "type": "array",
              "items": { "type": "string" },
              "description": "批量查询多个文件的编辑历史"
            },
            "limit": {
              "type": "integer",
              "description": "每文件最多返回条数（默认10，最大50），最新在前"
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
    },
    "job_output": {
      "type": "function",
      "function": {
        "name": "job_output",
        "description": "读取后台 shell job 输出流（配 run_code background=true 用）。action=read 立即返回当前累积输出（不阻塞）；action=list 列出全部后台 job。finished/exit_code 标记 job 终态；wait_new_s>0 可等新输出到达（最多 30s）。适合长任务渐进式读流：先读看进度，未完再 job_wait 或稍后再读增量。",
        "parameters": {
          "type": "object",
          "properties": {
            "action": {
              "type": "string",
              "enum": ["read", "list"],
              "description": "read=读指定 job 输出流（默认），list=列出全部后台 job"
            },
            "job_id": {
              "type": "string",
              "description": "后台任务 ID（run_code background=true 返回的 job_id；action=read 时必填）"
            },
            "offset": {
              "type": "integer",
              "description": "从输出第几字节开始读（默认 0；上次返回的 next_offset 原样传回即增量续读）"
            },
            "tail": {
              "type": "integer",
              "description": "只读末尾 N 行（默认 0=从 offset 起全读）"
            },
            "which": {
              "type": "string",
              "enum": ["stdout", "stderr"],
              "description": "读哪条流（默认 stdout）"
            },
            "wait_new_s": {
              "type": "number",
              "description": "等待新输出的秒数（0=立即返回；>0 最多等 30s，期间有新输出即提前返回）"
            },
            "max_bytes": {
              "type": "integer",
              "description": "单次读取最大字节数（默认 60000，防爆内存）"
            }
          },
          "required": []
        }
      }
    },
    "job_wait": {
      "type": "function",
      "function": {
        "name": "job_wait",
        "description": "等待后台 shell job 完成或超时（配 run_code background=true 用）。阻塞最多 timeout_s 秒（默认 30，上限 600），job 结束立即提前返回；返回快照 state=finished/failed/killed/running + 到期时尾部输出 + exit_code（结束时）。比 sleep+job_output 轮询更省轮次。",
        "parameters": {
          "type": "object",
          "properties": {
            "job_id": {
              "type": "string",
              "description": "后台任务 ID"
            },
            "timeout_s": {
              "type": "integer",
              "description": "最长等待秒数（默认 30，上限 600）；到时 job 未完则返回快照+wait_timeout=true 可续等"
            }
          },
          "required": ["job_id"]
        }
      }
    },
    "job_kill": {
      "type": "function",
      "function": {
        "name": "job_kill",
        "description": "终止后台 shell job 及其整棵进程树（配 run_code background=true 用）。kill 后 job 标记 killed、输出流封口；已 finished/killed 的 job 幂等返回当前终态不报错。reason 可选留痕。",
        "parameters": {
          "type": "object",
          "properties": {
            "job_id": {
              "type": "string",
              "description": "后台任务 ID"
            },
            "reason": {
              "type": "string",
              "description": "终止原因留痕（≤120 字，默认 manual）"
            }
          },
          "required": ["job_id"]
        }
      }
    }
  },
  categories: {} // 分类统一在 tools-defs-categories.js 注册
});
