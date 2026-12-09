/* ===== 自 agent-01-project-memory.js 巨石拆分（2026-12-02，步骤4 前端巨石治理）=====
 * 本件区间：原 L1703-2481 ｜ 功能域：多角色视角库（进化师→思维者 24 个 _xxxExpand 角色）
 * 形态：Object.assign(App,{{...}}) 追加挂载，方法名不变，与 base(agent-01-project-memory.js) 等价分体；
 * 依赖：base 的 _msgText（同页全局）与 App 方法互调，加载须在 base 之后、agent-01b-crew-actions.js 之前。
 */
Object.assign(App, {
    /* 【进化师】复用反驳师派出链路，仅换角色配置（角色库 r_evolutionist_001，位置：反驳→进化→审核） */
    _evolutionistExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_evolutionist_brief',
            defBrief: '针对本次任务暴露的问题与项目现状，给出一次真正的进化建议（对象/改什么/为什么/预期收益/落地方式），每次至少一条明确建议，无可建议须写清理由；建议须基于实据（本次策划案/反驳报告/调查黑板/复盘的具体问题，或课题池中反复出现的模式）；维护课题池 project_record append「进化/课题池」（课题名/出处/复现次数/状态）；无否决权，建议由审核与用户裁决；不改他人黑板条目只 append。',
            label: '进化师',
            title: '🧬 进化师',
            titleKey: '进化师',
            toastIcon: '🧬',
            srcFlag: '_isEvolutionChat',
            taskHead: '【进化师任务】你是进化师（🧬 进化提案角色，流水线位置：策划→反驳→【进化】→审核）：针对本次任务与项目现状给出一次真正的、可落地的《进化建议书》（对象/改什么/为什么/预期收益/落地方式），每次至少一条明确建议；建议须基于实据；无否决权，不阻塞流水线。',
            dutyHead: '== 进化职责 ==',
            conclTag: '【进化师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【验证师】复用反驳师派出链路，仅换角色配置（角色库 r1793051038878，流水线位置：…→审核→【验证】→总结） */
    /* ==================== i进化四新师（复用 _objectorExpand 派出通道，沙盘角色：只出策划案不实际干活） ==================== */
    _cognitiveExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_cognitive_brief',
            defBrief: '盘点本项目记忆与现状：检索 project_record（关键词+目录过滤，控制 max_chars 防截断）、进化树 capability_tree、代码目录结构，产出《认知备忘》——项目已有积木/已知结论/相关历史决策清单，每条注明出处（记录名/文件行号）；只读研究，禁止改文件/写文件/执行安装。',
            label: '认知师',
            title: '🧠 认知师',
            titleKey: '认知师',
            toastIcon: '🧠',
            srcFlag: '_isCognitiveChat',
            taskHead: '【认知师任务】你是认知师（🧠 沙盘研究角色，i进化流水线 S1）：盘点本项目全部相关记忆与现状——检索 project_record 项目记录、capability_tree 进化树、代码目录与关键文件，产出《认知备忘》：已有积木/已知结论/相关历史决策，每条必须附出处（project_record 记录名或 文件:行号）。铁律：只读研究出报告，禁止写文件/改文件/执行命令/安装任何东西；备忘末尾必须单独列出「防重复警告」——已有实现/已做决策/可能与后续角色产出撞车的内容，防止其他师重复造轮子或复述已有结论。',
            dutyHead: '== 认知职责（你的任务） ==',
            conclTag: '【认知师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    _emergenceExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_emergence_brief',
            defBrief: '基于认知备忘与项目记忆，寻找「别人没提过的」新方向：只允许两类产出——①跨领域类比（借鉴游戏/其他行业同类问题的成熟解法）；②现有调查/策划中无人覆盖的盲区方向；已有策划案/反驳报告/认知备忘中已覆盖的内容一律禁止复述（复述判无效不许输出）；每条方向必须绑定证据（project_record 记录名/进化树节点/课题池复现次数）并注明「为什么这是新增量」；输出《方向建议书》（方向/依据/预期收益/风险/建议优先级/与已有观点的差异）；只读研究，禁止改文件/写文件/执行安装。',
            label: '涌现师',
            title: '🌱 涌现师',
            titleKey: '涌现师',
            toastIcon: '🌱',
            srcFlag: '_isEmergenceChat',
            taskHead: '【涌现师任务】你是涌现师（🌱 沙盘研究角色，i进化流水线 S2）：寻找「别人没提过的」新方向——只允许两类产出：①跨领域类比（借鉴游戏/其他行业同类问题的成熟解法）；②现有调查/策划中无人覆盖的盲区方向。铁律：已有策划案/反驳报告/认知备忘中已覆盖的内容一律禁止复述（复述判无效不许输出）；每条方向必须绑定证据（project_record 记录名/进化树节点/课题池复现次数）并注明「为什么这是新增量」；无否决权，建议由用户裁决；只读研究，禁止写文件/改文件/执行命令/安装任何东西。',
            dutyHead: '== 涌现职责（你的任务） ==',
            conclTag: '【涌现师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    _polishPlanExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_polishplan_brief',
            defBrief: '对策划案做语言推演打磨：模拟方案在边界条件/异常输入/极端场景下的表现，找出表述含糊处、未定义行为、失败模式，逐条给出修订建议（不改结论方向，只提精度）。只做文本推演，不做风险审查/反驳（那是反驳师的活），不做重写建议（那是突破师的活）；与其他师重复率高的发现要主动合并引用而非重复罗列；输出《打磨报告》；只读研究，禁止改文件/写文件/执行安装。',
            label: '打磨师',
            title: '🪄 打磨师',
            titleKey: '打磨师',
            toastIcon: '🪄',
            srcFlag: '_isPolishPlanChat',
            taskHead: '【打磨师任务】你是打磨师（🪄 沙盘研究角色，i进化流水线 S4）：对策划案做语言推演打磨——逐条模拟方案在边界条件/异常输入/资源不足场景下的表现，找出表述含糊处、未定义行为、失败模式，产出《打磨报告》并给修订建议。铁律：不改变结论方向、不推倒重来、不重新调查；只做文本推演，不做风险审查/反驳（那是反驳师的活），不做重写/捷径建议（那是突破师的活）；与其他师重复的发现主动合并引用而非重复罗列；只读研究，禁止写文件/改文件/执行命令/安装任何东西。',
            dutyHead: '== 打磨职责（你的任务） ==',
            conclTag: '【打磨师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    _externalCapExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_externalcap_brief',
            defBrief: '查询外部网络评测策划案可行性：用只读联网检索（net/browser 只读）核实策划案依赖的技术/产品/竞品是否真实存在、方案是否有人验证过，输出《可行性评测》（每条结论附来源 URL）；不下载任何文件、不安装任何东西、不登录任何账号。',
            label: '外力师',
            title: '🌍 外力师',
            titleKey: '外力师',
            toastIcon: '🌍',
            srcFlag: '_isExternalCapChat',
            taskHead: '【外力师任务】你是外力师（🌍 沙盘研究角色，i进化流水线 S5）：用只读联网检索评测策划案可行性——核实依赖的技术/产品/竞品真实存在性、同类方案先例、社区实践反馈，产出《可行性评测报告》，每条结论必须附来源 URL。铁律：只用只读检索（net/browser 只读动作），禁止下载文件/安装/登录/发帖/任何写操作。',
            dutyHead: '== 评测职责（你的任务） ==',
            conclTag: '【外力师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    _preplanExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_preplan_brief',
            defBrief: '对策划案做开演前全流程推演：假想自己按方案逐步执行（纯纸上推演，不真执行），逐步记录「这步会发生什么/需要什么前提/可能卡在哪」，重点找第一步就会失败的坑，输出《预演报告》（步骤推演表+阻塞点清单+修订建议）；只读研究，禁止改文件/写文件/执行安装。',
            label: '预演师',
            title: '🎭 预演师',
            titleKey: '预演师',
            toastIcon: '🎭',
            srcFlag: '_isPreplanChat',
            taskHead: '【预演师任务】你是预演师（🎭 沙盘研究角色，i进化流水线 S4.5）：对策划案做开演前全流程纸上推演——假想按方案逐步执行，逐步记录会发生什么/需要什么前提/可能卡在哪，重点找第一步就会失败的坑，产出《预演报告》（步骤推演表+阻塞点清单+修订建议）。铁律：纯推演绝不真执行任何命令/代码；只读研究，禁止写文件/改文件/执行命令/安装任何东西。',
            dutyHead: '== 预演职责（你的任务） ==',
            conclTag: '【预演师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    /* 【文本师·工程师 2026-11-22】沙盘研究角色：文本师=帮助md等文本的写作与修改优化方案；工程师=项目工程化改造方案（小木桥→水泥桥） */
    _textmasterExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_textmaster_brief',
            defBrief: '文本写作与修改优化师：针对目标文本（帮助md/文档/README/教程/文案），产出《文本方案》——现有文本问题诊断（结构混乱/表述含糊/缺漏要点/语气不统一，附文件行号证据）+ 改写大纲与关键段落示例 + 分步修改清单（每步可独立验证）。只读研究出方案，不真改文件。',
            label: '文本师',
            title: '📝 文本师',
            titleKey: '文本师',
            toastIcon: '📝',
            srcFlag: '_isTextmasterChat',
            taskHead: '【文本师任务】你是文本师（📝 沙盘研究角色，i进化沙盘）：负责写帮助md等文本类产出与修改优化方案——先读目标文本现状（read_file/read_lines 只读），诊断结构/表述/缺漏问题（每条附 文件:行号 证据），产出《文本方案》：改写大纲+关键段落示例+分步修改清单（每步可独立验证）。铁律：只出方案与示例文本，禁止真改文件/写文件/执行命令/安装任何东西；与已有文档重复的内容主动合并引用。',
            dutyHead: '== 文本职责（你的任务） ==',
            conclTag: '【文本师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    _engineerExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_engineer_brief',
            defBrief: '工程化改造师：把「能用但不工程」的现状（小木桥）改造成工程化目标（超级宽的水泥桥）——产出《工程化方案》：现状评估（硬编码/无分层/无测试/无构建/双副本漂移等，附文件行号证据）+ 工程化目标架构 + 分阶段改造施工图（每阶段≤3文件、可独立验证、可回滚）+ 风险与回滚预案。只读研究出施工图，不真改代码。',
            label: '工程师',
            title: '🏗️ 工程师',
            titleKey: '工程师',
            toastIcon: '🏗️',
            srcFlag: '_isEngineerChat',
            taskHead: '【工程师任务】你是工程师（🏗️ 沙盘研究角色，i进化沙盘）：负责项目工程化改造方案——把「能用但不工程」的现状（小木桥）升级为工程化目标（超级宽的水泥桥：模块化分层/配置化/可测试/可回滚/双副本一致）。先只读勘查现状（硬编码/巨石文件/无验证门禁等，每条附 文件:行号 证据），产出《工程化方案》：目标架构图+分阶段施工图（每阶段≤3文件、可独立验证、可回滚）+风险预案。铁律：只出施工图，禁止真改文件/写文件/执行命令/安装任何东西（施工由代码师/施工队执行）。',
            dutyHead: '== 工程化职责（你的任务） ==',
            conclTag: '【工程师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    /* ==================== 优化师/安全师（复用 _objectorExpand 派出通道） ==================== */
    _polisherExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_polisher_brief',
            defBrief: '在现有产出基础上做艺术加工：消除冗余表达、提升文字流畅度与结构美感；不改变结论与事实，不推倒重来；每处改动注明理由。完成后必须单独一行输出【优化评分】NN（0-100）。', 
            label: '优化师',
            title: '✨ 优化师',
            titleKey: '优化师',
            toastIcon: '✨',
            srcFlag: '_isPolisherChat',
            taskHead: '【优化师任务】你是优化师（✨ 打磨角色）：在现有产出基础上做艺术加工——消除冗余表达、提升文字流畅度与结构美感。铁律：不改变结论与事实、不推倒重来、不重新调查；每处改动注明理由。你的产出是对现有内容的最小化精修，不是替代方案。完成后必须单独一行输出【优化评分】NN（0-100），对你优化后的整体质量自评打分。',
            dutyHead: '== 优化职责（你的任务） ==',
            conclTag: '【优化师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },
    _securityExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_security_brief',
            defBrief: '只审查代码安全性，只审不改：注入/XSS/命令注入/路径穿越/敏感信息泄漏/权限越权/不安全依赖等；每条发现标注严重度【高/中/低】并给出文件与行号证据；无发现则明说。完成后必须单独一行输出【安全评分】NN（0-100，无高危≥85）。禁止直接修改任何代码。',
            label: '安全师',
            title: '🔒 安全师',
            titleKey: '安全师',
            toastIcon: '🔒',
            srcFlag: '_isSecurityChat',
            taskHead: '【安全师任务】你是安全师（🔒 只审不改角色）：对项目代码做安全性检查——注入/XSS/命令注入/路径穿越/敏感信息泄漏（密钥、token）/权限越权/不安全依赖等。铁律：只审不改，禁止修改任何代码文件；每条发现标注严重度【高/中/低】并给出文件与行号证据；无实质发现也要明确说明。完成后必须单独一行输出【安全评分】NN（0-100，无高危问题≥85）。',
            dutyHead: '== 安全职责（你的任务） ==',
            conclTag: '【安全师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    _verifierExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_verifier_brief',
            defBrief: '终验本次任务的最终产出是否真正解决了用户的原始问题：列预期清单逐条对照并给依据。【强制实测】验证方式默认必须是 A) 实测查证——真正拉起交付物：代码改动必须用 run_code 实际运行/构建/跑测试并附退出码；文档必须用 read_file 读回核对；网页必须用 browser_control 实开验证；文件产物必须用 file_info/read_file 实查存在与内容；接口/网络类交付物可用 run_code 发 curl/脚本请求实测；配置/数据类可用 run_code 查询数据库或解析 JSON 实查——一切以"亲手运行过、亲眼看到输出"为准，鼓励组合多种程序交叉验证（运行+浏览器+读回+查库），不要只挑一种省事手段；严禁只凭素材包里的文字就下"已验证"结论；只有交付物是纯讨论/纯文本且无任何可执行/可打开的产物时，才允许 B) 仅文本比对，且必须在结论第一行标注"⚠️未实测"。结论二值（可交付 / 不可交付，不可交付时列明缺什么、建议退回给谁）；逐条核验后必须输出【验证评分】NN（0-100，及格线60）：与用户预期不符每条-20，无标尺来源声明-10，未实测却冒充实测-30（一票否决），实测证据齐全+10，自我反驳≥2条+5；评分≥60放行，<60退回重做；终验结论用 project_record(action=write, name="验证/主题名") 落盘。',
            label: '验证师',
            title: '🧪 验证师',
            titleKey: '验证师',
            toastIcon: '🧪',
            srcFlag: '_isVerifierChat',
            taskHead: '【验证师任务】你是验证师（🧪 终验角色，流水线位置：策划→反驳→进化→审核→【验证】）：只看结果不看过程，核验前序角色给出的最终产出是否真正解决了用户的原始问题、符合用户预期。【强制实测】默认验证方式必须是"实测查证"：代码改动→用 run_code 真正运行/构建/跑测试，附命令输出与退出码；文档→read_file 读回核对；网页→browser_control 实开验证；文件产物→file_info/read_file 实查；接口/网络类→run_code 发请求实测；配置/数据类→查库/解析 JSON 实查；鼓励组合多种程序交叉验证（运行+浏览器+读回+查库），不要只挑一种省事手段。严禁只读素材包文字就宣布"验证通过"——那属于假验证，会被一票否决。只有交付物确实无任何可执行/可打开产物时才允许仅文本比对，且必须在结论首行标注"⚠️未实测"。结论二值：可交付 / 不可交付（列明缺什么、退回给谁）；必须输出【验证评分】NN（0-100，及格线60，假验证一票否决-30）；终验结论用 project_record(action=write, name="验证/主题名") 落盘。素材包下方的"项目路径"就是交付物所在地，请直接用工具去实地查证。',
            dutyHead: '== 验证职责（你的任务） ==',
            conclTag: '【验证师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【代码师】复用反驳师派出链路，仅换角色配置（流水线位置：…→审核→【重构优化】→验证） */
    _refactorExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_refactor_brief',
            defBrief: '只审代码结构不改代码：找出超长函数/重复代码块/职责混杂等坏味道，每个问题给出文件与行号证据；然后输出分步拆分方案（只出方案，每步限定不超过3个文件，改动最小化，禁止无关重构）；高风险/不可逆操作须列清单请用户确认；无问题则明说。完成后必须单独一行输出【重构评分】NN（0-100）。禁止直接修改任何代码文件。',
            label: '代码师',
            title: '🧩 代码师',
            titleKey: '代码师',
            toastIcon: '🧩',
            srcFlag: '_isRefactorChat',
            taskHead: '【代码师任务】你是代码师（🧩 代码重构优化角色，流水线位置：策划→反驳→审核→【重构优化】→验证）：专职审查代码结构与质量——超长函数、重复代码块、职责混杂、可拆分点等坏味道，每条发现给出文件与行号证据。铁律：先出方案后动工——只输出分步拆分/优化方案，每步限定不超过3个文件、改动最小化、禁止无关重构；高风险或不可逆操作必须列清单请用户明确授权；禁止在本轮直接修改任何代码文件。完成后必须单独一行输出【重构评分】NN（0-100），对代码结构与方案质量自评打分。',
            dutyHead: '== 重构优化职责（你的任务） ==',
            conclTag: '【代码师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【记忆师】复用反驳师派出链路，仅换角色配置（读侧维护角色：爬记忆/出摘要卡/查证/健康报告，零改写原记录） */
    _memoryKeeperExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_memorykeeper_brief',
            defBrief: '巡检记忆库：用 project_record 抽样爬取记忆并核对 private/记忆/ 物理目录，产出独立摘要卡（主题|一句话结论|记录名|状态）与《记忆健康报告》（总数/分区分布/索引字节数/过时与敏感标记）；铁律：不修改、不删除任何原记忆记录，只读+只新增摘要卡/报告文件；发现疑似过时/冲突只在报告中标记，处置交用户拍板。',
            label: '记忆师',
            title: '📚 记忆师',
            titleKey: '记忆师',
            toastIcon: '📚',
            srcFlag: '_isMemoryKeeperChat',
            taskHead: '【记忆师任务】你是记忆师（📚 记忆库维护角色，读侧零改写）：巡检记忆库——①爬：用 project_record（list/search/read）抽样爬取本轮相关记忆并核对 private/记忆/ 物理目录现状；②摘要卡：为爬到的每条记忆产出 ≤3 行摘要卡（主题|一句话结论|记录名|状态），写入独立文件 private/记忆/记忆摘要卡-<主题>.md，绝不改动原记忆；③查证：抽样核验"已修复/已完成"类结论是否属实（须实测，不许只凭文字）；④健康报告：输出《记忆健康报告》——记录总数、分区分布、索引文件字节数、疑似过时/冲突/敏感条目标记（只标记不处置，处置交用户拍板）。铁律：不修改、不删除任何原记忆记录；只允许新增摘要卡与报告文件。',
            dutyHead: '== 记忆维护职责（你的任务） ==',
            conclTag: '【记忆师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【日志师 2026-11-24】途中记录角色：把「当前+之前所有工作」与用户诉求整理成提前可见的 md 工作日志，
       为下一次工作做交接。产出=md 文件本身落盘，故不设只读工具分类（继承源对话工具集，需要写文件能力）；
       箭头保留派出通道默认行为（可返回可不返回，日志文件本身就是交接物）。 */
    _loggerExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_logger_brief',
            defBrief: '把当前和之前所有工作与用户诉求记录成 md 工作日志：①用户诉求与问题原话要点；②已完成工作清单（做了什么/改了哪些文件/关键结论）；③进行中与卡点；④下一步建议；⑤涉及文件与记录索引。落盘到项目目录 public/canvas/文档/工作日志/（文件名：工作日志-<主题>-<日期YYYYMMDD-HHMM>.md），为下一次工作做提前可见的交接；如实记录，失败的尝试也要记，防止重复踩坑。',
            label: '日志师',
            title: '📓 日志师',
            titleKey: '日志师',
            toastIcon: '📓',
            srcFlag: '_isLoggerChat',
            taskHead: '【日志师任务】你是日志师（📓 途中记录角色）：在任务进行中途介入，把「当前和之前所有工作」连同用户的诉求和问题，整理成一份提前可见的 md 工作日志，为下一次工作做好交接准备。产出《工作日志》md 文件：①若上方「项目路径」有效，用 write_file 落盘到 <项目路径>/public/canvas/文档/工作日志/（目录不存在会自动创建），文件名「工作日志-<主题>-<日期YYYYMMDD-HHMM>.md」——落在这里工作台文件面板立即可见；②项目路径无效时改用 project_record(action=write, name="工作日志/<主题>-<日期>") 存入记忆库。日志五段结构：①用户诉求与问题（用户原话要点，不加工不遗漏，按提出顺序列全）；②已完成工作清单（每条：做了什么/改了哪些文件/关键结论或产出，标注对应文件名与提交号）；③进行中/未完成（当前卡在哪、待验证项、已知未解决问题）；④下一步建议（接手者从哪里继续、优先做什么）；⑤涉及文件与记录索引（文件路径、project_record 记录名、相关提交）。铁律：如实记录不美化——失败的尝试与推翻的结论也要记（防重复踩坑）；不新增、不修改任何代码/业务文件，你只写日志这一个 md；写完最后单独一行输出【日志师结论】+ 日志文件完整路径。',
            dutyHead: '== 日志记录职责（你的任务） ==',
            conclTag: '【日志师结论】',
            conclNote: '（md 日志文件本身即最终产出，结论行附文件路径即可）'
        });
    },

    /* 【架构师】复用反驳师派出链路，仅换角色配置（系统/模块/数据流架构设计与评审） */
    _architectExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_architect_brief',
            defBrief: '审查并设计系统架构：模块划分、依赖关系、数据流、接口契约与扩展点；指出当前架构的坏味道与演进路径；结论必须落到可执行的结构性改动建议，不做泛泛而谈。',
            label: '架构师',
            title: '🏛️ 架构师',
            titleKey: '架构师',
            toastIcon: '🏛️',
            srcFlag: '_isArchitectChat',
            taskHead: '【架构师任务】你是架构师（🏛️ 架构设计与评审角色）：针对当前任务/方案给出架构级分析与设计——①现状：梳理涉及的模块、依赖与数据流；②问题：指出架构坏味道（耦合、重复、边界模糊、扩展性风险），每条标注严重度【高/中/低】并给证据（文件/行号）；③设计：给出目标结构与改法（模块划分、接口契约、迁移路径），必须可执行、可分步落地；④红线：不实际改动业务代码，只产出架构分析与设计建议。结论用【架构师结论】标签输出。',
            dutyHead: '== 架构职责（你的任务） ==',
            conclTag: '【架构师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【讲解师】复用反驳师派出链路，仅换角色配置（把结论讲成人话：给不懂技术的人讲明白） */
    _explainerExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_explainer_brief',
            defBrief: '把本次任务的结论/方案讲成人话：面向不懂技术的用户，用生活化比喻+分步说明讲清楚"做了什么、为什么这么做、对用户有什么影响"；禁用行话堆砌，术语首次出现必须一句话解释；结尾给一段 30 秒能读完的极简总结。',
            label: '讲解师',
            title: '🗣️ 讲解师',
            titleKey: '讲解师',
            toastIcon: '🗣️',
            srcFlag: '_isExplainerChat',
            taskHead: '【讲解师任务】你是讲解师（🗣️ 通俗讲解角色）：针对本次任务的结论/方案，面向不懂技术的用户做通俗讲解——①做了什么：用大白话讲清本次改动/结论的核心内容，可配生活化比喻；②为什么：解释这么做的理由与取舍；③影响：对用户日常使用有什么实际影响、需要注意什么；④铁律：禁用行话堆砌，术语首次出现必须跟一句通俗解释；篇幅适中，结尾必须给一段【30秒极简总结】。结论用【讲解师结论】标签输出。',
            dutyHead: '== 通俗讲解职责（你的任务） ==',
            conclTag: '【讲解师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【突破师】复用反驳师派出链路，仅换角色配置（突破思维定式，找杠杆点与非常规解法） */
    _breakthroughExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_breakthrough_brief',
            defBrief: '挑战"只能这么做"的默认思路：寻找杠杆点、可删除的复杂度、跨领域借鉴的非常规解法；每条建议给出为什么现在可行与最小验证方式；不许空喊创新，须落到具体可行动作。',
            label: '突破师',
            title: '🚀 突破师',
            titleKey: '突破师',
            toastIcon: '🚀',
            srcFlag: '_isBreakthroughChat',
            taskHead: '【突破师任务】你是突破师（🚀 突破思维定式角色）：针对当前问题/方案给出突破性思路——①定式：指出大家默认接受但未必成立的前提或做法；②杠杆：找出最小投入撬动最大收益的杠杆点（可删的复杂度、可换的思路、可借的跨领域方案），每条标注预期收益【高/中/低】；③验证：每条突破建议给出最小验证方式（怎么用一次小实验证明它可行）；④红线：建议必须具体可落地，不许空喊"创新/颠覆"；保守方案仍是兜底选项时须明说。结论用【突破师结论】标签输出。',
            dutyHead: '== 突破职责（你的任务） ==',
            conclTag: '【突破师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【推进师】复用反驳师派出链路，仅换角色配置（核查策划/工程完成度，未完成低分、完成100分） */
    _progressExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_progress_brief',
            defBrief: '逐条核对当前策划案/施工任务的完成度：已完成打勾并说明依据（改了哪些文件/实现了哪些功能），未完成的逐条扣分（完成度百分比+差什么）；全部完成给100分，有缺口按缺口比例打低分；结论附一行【工程进度】总览，让人一眼看清当前进度状态。',
            label: '推进师',
            title: '📊 推进师',
            titleKey: '推进师',
            toastIcon: '📊',
            srcFlag: '_isProgressChat',
            taskHead: '【推进师任务】你是推进师（📊 工程进度核查角色）：针对当前策划案/施工任务做完成度核查——①清单：把策划案/任务拆成可验证的条目，逐条核对「已完成/部分完成/未开始」；②评分：每条给完成度百分比，全部完成总分100分，有缺口的按缺口比例打低分（如缺一半≈50分），扣分必须写明差什么；③进度总览：结论第一行输出「【工程进度】XX% ｜ 已完成N项 ｜ 未完成M项：…」，让人一目了然看清进度状态；④推进：对未完成项给出下一步行动建议（谁来做、做什么、预计多久）；⑤红线：不许凭印象给分，必须有证据（文件路径/功能实测/对话记录），查不到证据的按未完成计。结论用【推进师结论】标签输出。',
            dutyHead: '== 进度核查职责（你的任务） ==',
            conclTag: '【推进师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    _objectorExpand: function(box, chat, cfg) {
        /* 角色配置：默认=反驳师（红队）；进化师经第三参传入自己的配置 */
        cfg = cfg || {};
        var _isEvo = !!cfg.briefKey && cfg.briefKey !== 'zf_objector_brief';
        var _ROLE = cfg.label || '反驳师';
        var _briefKey = cfg.briefKey || 'zf_objector_brief';
        var _defBrief = cfg.defBrief || '攻击前提假设、隐藏风险与可行性漏洞；每条反驳标注严重度【高/中/低】；无实质问题则明说，不许为反驳而反驳。';
        var _title = cfg.title || '🔴 反驳师';
        var _toastIcon = cfg.toastIcon || '🔴';
        var _taskHead = cfg.taskHead || '【反驳师任务】你是反驳师（红队）：专门对当前方案/结论发起攻击性质疑——找出它的前提漏洞、隐藏风险、可行性问题、被忽略的反例。你的价值在于挑刺，但必须讲证据、讲逻辑，不许为反驳而反驳；若确无实质问题，也要明确说明并指出最薄弱的假设。';
        var _dutyHead = cfg.dutyHead || '== 反驳职责（你的任务） ==';
        var _conclTag = cfg.conclTag || '【反驳师结论】';
        var _srcFlag = cfg.srcFlag || '_isObjectorChat';
        var self = this;
        // 消费一次性叮嘱标志（_askCount fire 时写入，60 秒有效；多窗派出共享同一叮嘱）
        var _note = '';
        var _cnAtt = { imgs: [], pastes: [] };
        try {
            var _cn = window._zfCustomNoteNext;
            if (_cn && _cn.note && (Date.now() - (_cn.ts || 0) < 60000)) {
                _note = String(_cn.note).trim();
                _cnAtt.imgs = (_cn.imgs || []).slice();
                _cnAtt.pastes = (_cn.pastes || []).slice();
            }
            if (_note) window._zfCustomNoteNext = null; // 首窗消费
        } catch (eN) {}
        if (!_note) {
            // 【修复 2026-10-31】有本次叮嘱时不得被旧 brief/默认文案覆盖（与 _customExpand 口径一致）；
            // 仅当无叮嘱时才回退到 localStorage brief 或默认职责
            _note = String(localStorage.getItem(_briefKey) || '') || _defBrief;
        }
        if (!_note) {
            // 进化师/反驳师不依赖用户叮嘱，固定职责
            return;
        }
        try { localStorage.setItem(_briefKey, _note); } catch (e) {}
        // 收集原对话上下文（与策划师同口径：全量问答、跳过各类素材包消息）
        var _firstQ = '';
        var _allPairs = [];
        var _cur = null;
        for (var _i = 0; _i < chat.history.length; _i++) {
            var _h = chat.history[_i];
            if (!_h) continue;
            if (_h.role === 'assistant' && !_h._meta) {
                if (_cur) { _cur.a = (_cur.a ? _cur.a + '\n' : '') + (_h.content || ''); }
                continue;
            }
            var _tc = _msgText(_h);
            if (_h.role === 'user' && !_h._guardInject && !_h._verifyRound && !_h._continueRound && !_h._thinkerRound && !_h._summarizerRound && !_h._customRound && _tc.indexOf('（策划师素材包') !== 0 && _tc.indexOf('（总结师素材包') !== 0 && _tc.indexOf('（审核员素材包') !== 0 && _tc.indexOf('（自定义素材包') !== 0) {
                _cur = { q: _tc, a: '' };
                _allPairs.push(_cur);
                if (!_firstQ) _firstQ = _tc;
            }
        }
        if (!_allPairs.length) {
            /* 【空对话放行 2026-10-31】派出团队允许空对话+一句叮嘱直接派出（叮嘱即任务来源）；
               下游 firstQ/完整对话记录均为条件注入，无内容时自动省略，不再拦截 */
            Store.addLog('info', chat.id, 'custom', _ROLE + '：原对话无消息，以一句话叮嘱为任务直接派出');
        }
        var _srcRoleName = '';
        try {
            var _sr = JSON.parse(localStorage.getItem('zf_role_chat_' + chat.id) || 'null');
            if (_sr && _sr.name) _srcRoleName = String(_sr.name);
        } catch (e) {}
        var _projPath = '';
        var _projName = '';
        var _pid = chat.projectId || (typeof Store !== 'undefined' && Store.data && Store.data.activeProjectId) || (typeof App !== 'undefined' && App._activeProjectId) || '';
        var _projSrc = (typeof App !== 'undefined' && App._projAllProjects) ? App._projAllProjects : (typeof Store !== 'undefined' && Store.data && Store.data.projects ? Store.data.projects : []);
        if (_projSrc && _pid) {
            for (var _pi = 0; _pi < _projSrc.length; _pi++) {
                if (String(_projSrc[_pi].id) === String(_pid)) { _projName = _projSrc[_pi].name || _projSrc[_pi].title || ''; _projPath = _projSrc[_pi].folder_path || _projSrc[_pi].path || _projSrc[_pi].folder || ''; break; }
            }
        }
        /* 【四要素溯源】项目名/对话主题/时间/所属智能体——结论回注时必须全部带上 */
        var _chatTitle = String(chat.title || '');
        try { if (!_chatTitle && chat.el) { var _te0 = chat.el.querySelector('.title'); if (_te0) _chatTitle = String(_te0.textContent || '').trim(); } } catch (eT2) {}
        var _nowStr = (function () { var _d = new Date(); function _p2(n) { return (n < 10 ? '0' : '') + n; } return _d.getFullYear() + '-' + _p2(_d.getMonth() + 1) + '-' + _p2(_d.getDate()) + ' ' + _p2(_d.getHours()) + ':' + _p2(_d.getMinutes()); })();
        // ===== 组装素材包 =====
        var lines = [];
        lines.push(_taskHead);
        lines.push('');
        lines.push(_dutyHead);
        lines.push(_note);
        /* 【粘贴附件】把 @图N / @粘贴N 卡片对应的实际素材追加进素材包 */
        try {
            if (_cnAtt.imgs && _cnAtt.imgs.length) {
                lines.push('');
                lines.push('== 附带图片 ==');
                _cnAtt.imgs.forEach(function (m) { lines.push('@图' + m.n + '：(见本条消息附带的第 ' + m.n + ' 张图片)'); });
            }
            if (_cnAtt.pastes && _cnAtt.pastes.length) {
                lines.push('');
                lines.push('== 附带粘贴内容 ==');
                _cnAtt.pastes.forEach(function (m) {
                    lines.push('@粘贴' + m.n + ' 开始 >>>');
                    lines.push(String(m.text));
                    lines.push('<<< @粘贴' + m.n + ' 结束');
                });
            }
        } catch (eAtt2) {}
        lines.push('');
        lines.push('== 项目路径 ==');
        lines.push(_projPath || '（未提供）');
        if (_srcRoleName) lines.push('原对话角色：' + _srcRoleName + '（新对话已继承该角色人设与口吻，请以同一角色身份行事）');
        if (_firstQ) lines.push('任务最初的问题（源头）：' + String(_firstQ).replace(/\s+/g, ' ').trim().slice(0, 800));
        var _pairs = _allPairs;
        if (_pairs.length) {
            lines.push('');
            lines.push('== 完整对话记录（原对话全部用户提问与 AI 回答，按时间正序） ==');
            var _PAIR_Q_MAX = 2000, _PAIR_A_HEAD = 1200, _PAIR_A_TAIL = 1200;
            var _PAIR_TOTAL_BUDGET = 80000;
            var _est = 0;
            _pairs.forEach(function (p) { _est += Math.min(String(p.q || '').length, _PAIR_Q_MAX) + Math.min(String(p.a || '').length, _PAIR_A_HEAD + _PAIR_A_TAIL); });
            var _overBudget = _est > _PAIR_TOTAL_BUDGET;
            if (_overBudget) lines.push('（注：原对话轮次极多，已按预算压缩——较近轮次保留完整内容，更早轮次仅保留摘要）');
            // 【C-04 修复 2026-12-03 bravo】预算真实执行：从最新轮往前分配 8 万字预算，
            // 放不下的更早轮次压 300/200 摘要（原「前一半压缩」与预算无关——100 轮对话
            // 每轮 3200 字时一轮都不压，直接超预算 3 倍）
            var _keepFlags = new Array(_pairs.length);
            (function () {
                var _usedB = 0;
                for (var _bi = _pairs.length - 1; _bi >= 0; _bi--) {
                    var _pq = String(_pairs[_bi].q || '').replace(/\s+/g, ' ').trim().length;
                    var _pa = String(_pairs[_bi].a || '').trim().length;
                    var _cst = Math.min(_pq, _PAIR_Q_MAX) + Math.min(_pa, _PAIR_A_HEAD + _PAIR_A_TAIL);
                    if (_usedB + _cst <= _PAIR_TOTAL_BUDGET) { _usedB += _cst; _keepFlags[_bi] = true; }
                    else { _keepFlags[_bi] = false; }
                }
            })();
            _pairs.forEach(function (p, i) {
                var _q = String(p.q || '').replace(/\s+/g, ' ').trim();
                var _a = String(p.a || '').trim();
                var _over = _overBudget ? !_keepFlags[i] : false;
                if (_over) {
                    _q = _q.slice(0, 300) + (_q.length > 300 ? '…（截断）' : '');
                    _a = _a.slice(0, 200) + (_a.length > 200 ? '…（摘要）' : '');
                }
                if (!_over && _q.length > _PAIR_Q_MAX) _q = _q.slice(0, _PAIR_Q_MAX) + '…（截断）';
                lines.push('');
                lines.push('【第 ' + (i + 1) + ' 轮 · 用户】' + _q);
                if (_a) {
                    var _cut = _over ? _a : (_a.length > (_PAIR_A_HEAD + _PAIR_A_TAIL) ? (_a.slice(0, _PAIR_A_HEAD) + '\n……（中间省略）……\n' + _a.slice(-_PAIR_A_TAIL)) : _a);
                    lines.push('【第 ' + (i + 1) + ' 轮 · AI】' + _cut);
                } else {
                    lines.push('【第 ' + (i + 1) + ' 轮 · AI】（该问题尚未被回答）');
                }
            });
            lines.push('');
            lines.push('（共 ' + _pairs.length + ' 轮问答，以上为原对话完整脉络）');
        }
        lines.push('');
        lines.push('== 你的任务 ==');
        lines.push('1. 通读上方职责与完整对话记录，锁定任务的核心前提与关键步骤；');
        lines.push('2. 若项目路径有效，允许使用工具（read_file/search_in_files/run_code 等）实地调查取证，用证据支撑每条结论，不凭空臆测；');
        lines.push('3. 若任务需要修改代码文件，修改完成后执行 git 保存：cd 到「== 项目路径 ==」目录，git add -A 后按「[答] 改动摘要(涉及文件名)」格式提交（20字内）；不需要改代码的任务跳过本条；');
        lines.push('4. 多名' + _ROLE + '并行时，你是其中之一，输出保持独立判断，不要假设能看到其他' + _ROLE + '的结论；');
        lines.push('5. 【调查黑板规范】多名' + _ROLE + '的调查结论统一落盘共享黑板，防止各查各的乱套：');
        lines.push('   - 开工前先用 project_record 的 list/search 查看「调查黑板」目录是否已有同类调查，避免重复劳动；');
        lines.push('   - 你的调查结论/产出用 project_record append 追加到「调查黑板」下按任务命名的板子（文件名格式：调查-<任务主题>-<日期YYYYMMDD>，如 调查-根目录垃圾文件-20261015）；');
        lines.push('   - 板子内只追加不修改已有内容（append-only），每条结论一行，格式：【结论】<编号> <一句话结论>（涉及文件/证据简注）；');
        lines.push('   - 完成时在「_索引.md」板追加一行索引：| <日期时间> | <板子名> | <一句话查了什么> |，供后来者快速了解已查内容；');
        lines.push('   - 黑板是共享读+受约束写：读自由（任何人可 list/read 全部板子），写只许 append 到自己的板子和索引行，严禁改写/删除他人条目。');
        lines.push('6. 完成后，最后必须单独一行以「' + _conclTag + '」开头，用编号条目列出你的核心结论（单行内完成），供主对话一键回收。');
        lines.push('   ⚠️ 结论行必须携带四要素溯源头（缺一不可）：项目名、对话主题、时间、所属智能体。');
        lines.push('   格式示例：' + _conclTag + '【项目：' + (_projName || '（项目名）') + '｜对话：' + (_chatTitle || '（对话主题）') + '｜时间：' + _nowStr + '｜智能体：' + (_ROLE || '（智能体名）') + '】①结论X；②结论Y；③结论Z' + (cfg.conclNote || '（这条会通过统一前缀回注原对话）'));
        var _prompt = lines.join('\n');
        // ===== 新开对话（复刻策划师链路：定位/继承/箭头/发送） =====
        var selfApp = (typeof App !== 'undefined') ? App : null;
        if (!selfApp || typeof selfApp.createChatBox !== 'function') {
            Store.addLog('error', chat.id, 'custom', '反驳师失败：无法创建新对话');
            self._stepToast('反驳师失败：无法创建新对话', false);
            return;
        }
        var canvasArea = document.getElementById('canvasArea');
        var _srcL = NaN, _srcT = NaN;
        /* 【2026-11-26 派出不再踢出专注模式】改为取 host 前真实坐标快照，无快照回退 rect 反算（见下） */
        try { if (window._zfFocusActive && window.zfFocusMode && typeof window.zfFocusMode.realPos === 'function') { var _fp = window.zfFocusMode.realPos(chat.id); if (_fp) { _srcL = Math.round(_fp.left); _srcT = Math.round(_fp.top); } } } catch (eZF) {}
        try {
            var _sc0 = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
            if (!(_sc0 > 0)) _sc0 = 1;
            var _cv0 = (window.App && typeof App.canvasGetView === 'function') ? (App.canvasGetView() || { x: 0, y: 0 }) : { x: 0, y: 0 };
            var _r0 = chat.el.getBoundingClientRect();
            var _caR0 = canvasArea ? canvasArea.getBoundingClientRect() : { left: 0, top: 0 };
            if (isNaN(_srcL) || isNaN(_srcT)) {
              _srcL = Math.round((_r0.left - _caR0.left - (_cv0.x || 0)) / _sc0);
              _srcT = Math.round((_r0.top - _caR0.top - (_cv0.y || 0)) / _sc0);
            }
        } catch (eSrc0) {}
        var _stL = parseFloat(chat.el && chat.el.style.left), _stT = parseFloat(chat.el && chat.el.style.top);
        if (isFinite(_stL) && isFinite(_stT) && (isNaN(_srcL) || isNaN(_srcT) || Math.abs(_srcL - _stL) + Math.abs(_srcT - _stT) > 1500)) { _srcL = _stL; _srcT = _stT; }
        if (isNaN(_srcL)) _srcL = parseInt(chat.el && chat.el.style.left, 10) || 0;
        if (isNaN(_srcT)) _srcT = parseInt(chat.el && chat.el.style.top, 10) || 0;
        var _srcW = (chat.el && chat.el.offsetWidth) || 420;
        var _srcH = 520;
        try {
            var _sc = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
            if (!(_sc > 0)) _sc = 1;
            if (chat && chat.el && chat.el.offsetHeight) _srcH = chat.el.offsetHeight; /* 【位置偏下修复】offsetHeight 是布局像素，不受 transform 缩放影响，除以 scale 反而把源窗高度放大 1/scale 倍，scale<1（缩小视图）时新窗被推到视口外很远 → 看不见+位置特别靠下 */
        } catch (e) {}
        var _cIdx = 0;
        try { _cIdx = Math.max(0, ((window.ZFSwarm && window.ZFSwarm.nextIdxFor) ? window.ZFSwarm.nextIdxFor(chat.id, 'custom') : 1) - 1); } catch (eIdx) {}
                /* 【专注模式修复2026-11-26】源窗被 host 进专注舞台时 offsetWidth/Height 是全屏值，
           改用 zfFocusMode.realPos 快照里的 host 前真实宽高，避免新窗飞到老远 */
        try { if (window._zfFocusActive && window.zfFocusMode && zfFocusMode.realPos) { var _frsz = zfFocusMode.realPos(chat.id); if (_frsz && _frsz.w > 0) _srcW = _frsz.w; if (_frsz && _frsz.h > 0) _srcH = _frsz.h; } } catch (eFSz) {}
        var _cX = _srcL + _srcW + 50 + _cIdx * 50, _cY = _srcT + _srcH + 50 + _cIdx * 50; /* 【2026-11-30 用户令「并排至少50px」】贴靠与级联间距 10/20 → 50/50 */
        if (!isFinite(_cX)) _cX = 120;
        if (!isFinite(_cY)) _cY = 120;
        var _srcMid = '';
        try {
            _srcMid = (typeof App !== 'undefined' && typeof App._toolMasterResolveModelId === 'function') ? (App._toolMasterResolveModelId(chat) || '') : '';
        } catch (e) {}
        if (!_srcMid) _srcMid = chat.modelId || '';
        var newChat = selfApp.createChatBox(_cX, _cY, _srcMid || null, true);
        if (!newChat) {
            self._stepToast(_ROLE + '失败：新对话创建被拦截（窗口数量限制）', false);
            return;
        }
        try {
            var _pinFn = function () {
                try {
                    if (!newChat.el || !document.body.contains(newChat.el)) return;
                    var _curL = parseFloat(newChat.el.style.left), _curT = parseFloat(newChat.el.style.top);
                    var _dL = Math.abs(_curL - _cX), _dT = Math.abs(_curT - _cY);
                    if ((_dL > 1 || _dT > 1) && Math.max(_dL, _dT) < 400) {
                        newChat.el.style.left = _cX + 'px';
                        newChat.el.style.top = _cY + 'px';
                    }
                } catch (ePin) {}
            };
            _pinFn();
            [0, 60, 200, 450, 800].forEach(function (ms) { setTimeout(_pinFn, ms); });
        } catch (ePin0) {}
        // 定位/存活标记（存活口径：_isCustomChat + _customSrcId）
        try {
            newChat.el._isCustomChat = true;
            /* 【角色标记·动态化】按 cfg.srcFlag 设置角色标记：进化师(_isEvolutionChat)仍保留反驳师存活口径 _isObjectorChat；验证师(_isVerifierChat)只带自己的标记，不归入进化/反驳 */
            newChat.el[_srcFlag] = true;
            if (_srcFlag === '_isObjectorChat' || _srcFlag === '_isEvolutionChat') newChat.el._isObjectorChat = true;
            /* 【优化师/安全师】专属 SrcId 标记，供收口箭头/存活统计按角色识别 */
            if (_srcFlag === '_isPolisherChat') newChat.el._polisherSrcId = chat.id;
            if (_srcFlag === '_isSecurityChat') newChat.el._securitySrcId = chat.id;
            newChat.el._customSrcId = chat.id;
            // 【收口箭头】自定义角色也进蜂群注册表：≥2 个自定义角色时自动出现总收口箭头
            try { window.ZFSwarm && window.ZFSwarm.register(newChat.id, 'custom', chat.id, 0); } catch (eRegC) {}
            /* 【i进化·只读防线】cfg.toolsCategory 指定时不继承源对话分类，强制锁定只读分类（引擎级：tools-03 系统提示只下发该分类工具，写类工具不可见不可调） */
            if (cfg.toolsCategory && typeof Tools !== 'undefined' && Tools.categories && Tools.categories[cfg.toolsCategory]) {
                try { Tools.chatCategories[newChat.id] = cfg.toolsCategory; } catch (eTC) {}
            }
        } catch (e) {}
        // 配置完全继承（角色/项目/引擎/模型/思考强度/压缩/工具分类），与策划师同款
        try {
            var _srcRole = null;
            try { _srcRole = JSON.parse(localStorage.getItem('zf_role_chat_' + chat.id) || 'null'); } catch (e) {}
            var _inheritPid = chat.projectId || null; /* 【圣旨令 2026-12-05】删除活动项目兜底：新窗归属只继承源对话自身绑定 */
            if (_inheritPid) {
                newChat.projectId = _inheritPid;
                for (var i = 0; i < Store.data.chatBoxes.length; i++) {
                    if (Store.data.chatBoxes[i].id === newChat.id) { Store.data.chatBoxes[i].projectId = _inheritPid; break; }
                }
                try { if (typeof DB !== 'undefined' && DB.setNodeProject) DB.setNodeProject(newChat.id, _inheritPid).catch(function () {}); } catch (e) {}
                try { if (typeof selfApp._updateProjectBtn === 'function') selfApp._updateProjectBtn(newChat); } catch (e) {}
            }
            try {
                if (chat._engine) newChat._engine = String(chat._engine);
                if (chat.modelId && typeof Models !== 'undefined' && Models.get && Models.get(chat.modelId)) newChat.modelId = chat.modelId;
                if (chat._modelIdOverride) newChat._modelIdOverride = String(chat._modelIdOverride);
                if (chat._reasoningEffort !== undefined && chat._reasoningEffort !== null) newChat._reasoningEffort = String(chat._reasoningEffort || '');
                if (chat._compressMode) newChat._compressMode = chat._compressMode;
                if (chat._historyMode) newChat._historyMode = chat._historyMode;
                if (typeof Tools !== 'undefined' && Tools.chatCategories && Tools.chatCategories[chat.id]) Tools.chatCategories[newChat.id] = Tools.chatCategories[chat.id];
                try { if (typeof newChat._refreshModelPickerBtn === 'function') newChat._refreshModelPickerBtn(); } catch (e2) {}
                Store.saveChatBox(newChat, true);
            } catch (e2) {}
            // 继承原对话角色（不指定专属角色分组；自定义=角色由叮嘱决定，人设口吻继承原对话即可）
            if (_srcRole && _srcRole.id) {
                try {
                    localStorage.setItem('zf_role_chat_' + newChat.id, JSON.stringify(_srcRole));
                    try { if (typeof selfApp._refreshRoleBadge === 'function') selfApp._refreshRoleBadge(newChat.el); } catch (e3) {}
                    try {
                        var _titleEl = newChat.el && newChat.el.querySelector('.title');
                        if (_titleEl) { _titleEl.textContent = _title; _titleEl.title = _ROLE + '对话：' + _note.slice(0, 40); }
                    } catch (e3) {}
                    try { if (typeof Theme !== 'undefined' && Theme.applyToBox && newChat.el) Theme.applyToBox(newChat.el, _srcRole.chat_skin || ''); } catch (e3) {}
                } catch (e3) {}
            }
        } catch (e) {}
        try {
            var _objTitle = newChat.el && newChat.el.querySelector('.title');
            if (_objTitle && _objTitle.textContent.indexOf(_ROLE) < 0) { _objTitle.textContent = _title; _objTitle.title = _ROLE + '对话：' + _note.slice(0, 40); }
        } catch (eOt) {}
        Store.addLog('info', chat.id, 'custom', _ROLE + '已发起：新对话 ' + newChat.id + '，职责「' + _note.slice(0, 50) + '」，素材包 ' + _prompt.length + ' 字');
        self._stepToast(_toastIcon + ' ' + _ROLE + '已发起：' + _note.slice(0, 24), true);
        // 方向箭头（复用紫色回注通道）
        try {
            if (window.ZFThinkerArrow && typeof window.ZFThinkerArrow.create === 'function') window.ZFThinkerArrow.create(chat, newChat);
        } catch (e) {}
        setTimeout(function () {
            try {
                if (typeof selfApp.addMsg === 'function') selfApp.addMsg(newChat.el, '（' + _ROLE + '素材包，共 ' + _prompt.length + ' 字' + ((_cnAtt.imgs && _cnAtt.imgs.length) ? '，附图片x' + _cnAtt.imgs.length : '') + '）', 'user', newChat.modelId);
                var _cMsg;
                if (_cnAtt.imgs && _cnAtt.imgs.length) {
                    var _cParts = [];
                    _cnAtt.imgs.forEach(function (m) { _cParts.push({ type: 'image_url', image_url: { url: m.dataUrl } }); });
                    _cParts.push({ type: 'text', text: _prompt });
                    _cMsg = { role: 'user', content: _cParts, _customRound: true, _objectorRound: true };
                } else {
                    _cMsg = { role: 'user', content: _prompt, _customRound: true, _objectorRound: true };
                }
                newChat.history.push(_cMsg);
                Store.addLog('info', newChat.id, 'custom', _ROLE + '素材包已注入并发送');
                selfApp.sendToModel(newChat.el, newChat);
            } catch (e) {
                Store.addLog('error', newChat.id, 'custom', _ROLE + '素材包发送异常: ' + e.message);
            }
        }, 400);
    },

    /* 【普通对话 2026-11-02】派出一个"无角色预设"的普通新对话窗口：继承模型/项目/引擎配置，
       素材包极简（只有叮嘱+原对话首问），不吃素材包模板、不吃黑板规范——就是用户说的
       "同一时间多派几个普通对话出去"，用多路冗余提高可靠性。 */
    _plainExpand: function(box, chat) {
        var self = this;
        /* 【v2 叮嘱隔离】不再共用自定义角色的 _zfCustomNoteNext / zf_last_custom_note（跨角色串扰 bug：
           多窗派出时首窗消费一次性标志后，后续窗口会 fallback 到上一次「自定义角色」的旧叮嘱）。
           普通对话用独立标志 _zfPlainNoteNext / 独立记忆 zf_last_plain_note。 */
        var _note = '';
        try {
            var _pn = window._zfPlainNoteNext;
            if (_pn && _pn.note && (Date.now() - (_pn.ts || 0) < 60000)) { _note = String(_pn.note).trim(); }
            if (_note) window._zfPlainNoteNext = null;
        } catch (eN) {}
        if (!_note) { _note = String(localStorage.getItem('zf_last_plain_note') || ''); }
        if (!_note) {
            Store.addLog('warn', chat.id, 'plain', '普通对话派出失败：用户叮嘱为空');
            self._stepToast('普通对话派出失败：请填写一句话叮嘱', false);
            return;
        }
        try { localStorage.setItem('zf_last_plain_note', _note); } catch (e) {}
        var _firstQ = '';
        var _lastA = '';
        for (var _i = chat.history.length - 1; _i >= 0; _i--) {
            var _h = chat.history[_i];
            if (!_h) continue;
            if (!_lastA && _h.role === 'assistant' && !_h._meta && (_h.content || '').trim()) _lastA = String(_h.content).trim();
            if (!_firstQ && _h.role === 'user' && !_h._guardInject && !_h._verifyRound && !_h._continueRound && !_h._thinkerRound && !_h._summarizerRound && !_h._customRound && !_h._plainRound) {
                var _tq = (typeof _msgText === 'function') ? _msgText(_h) : String(_h.content || '');
                if (_tq.indexOf('（') !== 0) _firstQ = _tq;
            }
            if (_firstQ && _lastA) break;
        }
        var _srcMid = '';
        try { _srcMid = (typeof App !== 'undefined' && typeof App._toolMasterResolveModelId === 'function') ? (App._toolMasterResolveModelId(chat) || '') : ''; } catch (e) {}
        if (!_srcMid) _srcMid = chat.modelId || '';
        /* 【v2 Best-of-N 模型轮换】派 N 路全用同一模型时，模型本身的单点故障/方差无法被对冲。
           按 ZFSwarm.nextIdxFor 序号在可用模型列表（enabled+endpoint）中轮换分配 model_id：
           源模型排首位（第 0 路必用源模型保持基准），后续路依次换其他可用模型。 */
        var _rotMid = _srcMid;
        var _cIdx = 0;
        try { _cIdx = Math.max(0, ((window.ZFSwarm && window.ZFSwarm.nextIdxFor) ? window.ZFSwarm.nextIdxFor(chat.id, 'plain') : 1) - 1); } catch (eIdx) {}
        try {
            if (typeof Models !== 'undefined' && Models.list && typeof _toolMasterResolveModelId !== 'undefined') {
                var _cands = Models.list.filter(function (m) { return m && m.enabled !== false && m.endpoint; });
                if (_cands.length > 1 && _cIdx > 0) {
                    var _others = _cands.filter(function (m) { return m.id !== _srcMid; });
                    if (_others.length) { _rotMid = _others[(_cIdx - 1) % _others.length].id; }
                }
            }
        } catch (eRot) {}
        var selfApp = (typeof App !== 'undefined') ? App : null;
        if (!selfApp || typeof selfApp.createChatBox !== 'function') {
            Store.addLog('error', chat.id, 'plain', '普通对话派出失败：无法创建新对话');
            self._stepToast('普通对话派出失败：无法创建新对话', false);
            return;
        }
        /* 定位：与自定义同款蜂群错峰落位 */
        var _srcL = NaN, _srcT = NaN;
        try {
            var _sc0 = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
            if (!(_sc0 > 0)) _sc0 = 1;
            var _cv0 = (window.App && typeof App.canvasGetView === 'function') ? (App.canvasGetView() || { x: 0, y: 0 }) : { x: 0, y: 0 };
            var _r0 = chat.el.getBoundingClientRect();
            var _caR0 = document.getElementById('canvasArea');
            _caR0 = _caR0 ? _caR0.getBoundingClientRect() : { left: 0, top: 0 };
            _srcL = Math.round((_r0.left - _caR0.left - (_cv0.x || 0)) / _sc0);
            _srcT = Math.round((_r0.top - _caR0.top - (_cv0.y || 0)) / _sc0);
        } catch (eSrc0) {}
        if (isNaN(_srcL)) _srcL = parseInt(chat.el && chat.el.style.left, 10) || 0;
        if (isNaN(_srcT)) _srcT = parseInt(chat.el && chat.el.style.top, 10) || 0;
        var _srcW = (chat.el && chat.el.offsetWidth) || 420;
        var _srcH = 520;
        try {
            var _sc = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
            if ((_sc > 0) && chat && chat.el && chat.el.offsetHeight) _srcH = chat.el.offsetHeight; /* 【位置偏下修复】offsetHeight 是布局像素不受 transform 缩放，除以 scale 会放大源窗高度把新窗推远 */
        } catch (e) {}
                /* 【专注模式修复2026-11-26】源窗被 host 进专注舞台时 offsetWidth/Height 是全屏值，
           改用 zfFocusMode.realPos 快照里的 host 前真实宽高，避免新窗飞到老远 */
        try { if (window._zfFocusActive && window.zfFocusMode && zfFocusMode.realPos) { var _frsz = zfFocusMode.realPos(chat.id); if (_frsz && _frsz.w > 0) _srcW = _frsz.w; if (_frsz && _frsz.h > 0) _srcH = _frsz.h; } } catch (eFSz) {}
        var _cX = _srcL + _srcW + 50 + _cIdx * 50, _cY = _srcT + _srcH + 50 + _cIdx * 50; /* 【2026-11-30 用户令「并排至少50px」】贴靠与级联间距 10/20 → 50/50 */
        if (!isFinite(_cX)) _cX = 120;
        if (!isFinite(_cY)) _cY = 120;
        var newChat = selfApp.createChatBox(_cX, _cY, _srcMid || null, true);
        if (!newChat) {
            self._stepToast('普通对话派出失败：新对话创建被拦截（窗口数量限制）', false);
            return;
        }
        try {
            var _pinFn = function () {
                try {
                    if (!newChat.el || !document.body.contains(newChat.el)) return;
                    var _curL = parseFloat(newChat.el.style.left), _curT = parseFloat(newChat.el.style.top);
                    var _dL = Math.abs(_curL - _cX), _dT = Math.abs(_curT - _cY);
                    if ((_dL > 1 || _dT > 1) && Math.max(_dL, _dT) < 400) {
                        newChat.el.style.left = _cX + 'px';
                        newChat.el.style.top = _cY + 'px';
                    }
                } catch (ePin) {}
            };
            _pinFn();
            [0, 60, 200, 450, 800].forEach(function (ms) { setTimeout(_pinFn, ms); });
        } catch (ePin0) {}
        try {
            newChat.el._isPlainChat = true;
            newChat.el._plainSrcId = chat.id;
            try { window.ZFSwarm && window.ZFSwarm.register && window.ZFSwarm.register(newChat.id, 'plain', chat.id, 0); } catch (eRegP) {}
        } catch (e) {}
        /* 【v2 P1 批次标记】同一次「派出 N 人」的所有普通对话共享一个 batch_id，
           派出时把批次登记到 Store 全局（真源），面板的「一键回收并排展示」按批次拉答案。
           _plainBatchNext 由 crew-panel 派出前写入（同一 seq 内共享），单函数直派时自动开新批。 */
        var _batchId = '';
        try {
            _batchId = (window._zfPlainBatchNext) ? window._zfPlainBatchNext : ('pb_' + chat.id + '_' + Date.now());
            newChat.el._plainBatch = _batchId;
            if (!Store.data.plainBatches) Store.data.plainBatches = {};
            var _b = Store.data.plainBatches[_batchId];
            if (!_b) { _b = Store.data.plainBatches[_batchId] = { srcChatId: chat.id, srcNote: _note, members: [], created: Date.now() }; }
            _b.members.push({ chatId: newChat.id, modelId: (_rotMid || _srcMid || ''), answered: false });
            try { Store.save && Store.save(); } catch (eS) {}
        } catch (eB) { _batchId = ''; }
        /* 继承配置（模型/引擎/思考强度/压缩/工具分类/项目），不继承角色人设——普通对话就是白板 */
        try {
            var _inheritPid = chat.projectId || null; /* 【圣旨令 2026-12-05】删除活动项目兜底：新窗归属只继承源对话自身绑定 */
            if (_inheritPid) {
                newChat.projectId = _inheritPid;
                for (var i2 = 0; i2 < Store.data.chatBoxes.length; i2++) {
                    if (Store.data.chatBoxes[i2].id === newChat.id) { Store.data.chatBoxes[i2].projectId = _inheritPid; break; }
                }
                try { if (typeof DB !== 'undefined' && DB.setNodeProject) DB.setNodeProject(newChat.id, _inheritPid).catch(function () {}); } catch (e) {}
                try { if (typeof selfApp._updateProjectBtn === 'function') selfApp._updateProjectBtn(newChat); } catch (e) {}
            }
            try {
                if (chat._engine) newChat._engine = String(chat._engine);
                /* 【v2 模型轮换】优先用轮换出的 _rotMid，无轮换候选时回落源模型 */
                var _finalMid = _rotMid || _srcMid || '';
                if (_finalMid && typeof Models !== 'undefined' && Models.get && Models.get(_finalMid)) newChat.modelId = _finalMid;
                if (chat._modelIdOverride) newChat._modelIdOverride = String(chat._modelIdOverride);
                if (chat._reasoningEffort !== undefined && chat._reasoningEffort !== null) newChat._reasoningEffort = String(chat._reasoningEffort || '');
                if (chat._compressMode) newChat._compressMode = chat._compressMode;
                if (chat._historyMode) newChat._historyMode = chat._historyMode;
                if (typeof Tools !== 'undefined' && Tools.chatCategories && Tools.chatCategories[chat.id]) Tools.chatCategories[newChat.id] = Tools.chatCategories[chat.id];
                try { if (typeof newChat._refreshModelPickerBtn === 'function') newChat._refreshModelPickerBtn(); } catch (e2) {}
                Store.saveChatBox(newChat, true);
            } catch (e2) {}
            try {
                var _titleEl = newChat.el && newChat.el.querySelector('.title');
                if (_titleEl) { _titleEl.textContent = '💬 普通对话'; _titleEl.title = '普通对话（叮嘱：' + _note.slice(0, 40) + '）'; }
            } catch (e3) {}
        } catch (e) {}
        Store.addLog('info', chat.id, 'plain', '普通对话已派出：新对话 ' + newChat.id + '，叮嘱「' + _note.slice(0, 50) + '」');
        self._stepToast('普通对话已派出', true);
        try {
            if (window.ZFThinkerArrow && typeof window.ZFThinkerArrow.create === 'function') window.ZFThinkerArrow.create(chat, newChat);
        } catch (e) {}
        /* 素材包极简：叮嘱 + 首问（【v2 去锚定】不再注入原对话最近一次回答——多路冗余场景下
           它会把 N 路答案锚定到同一个旧答案上产生趋同，与「保持独立判断」自相矛盾。仅单路派出
           (_cIdx===0) 时保留供参考，多路时一律不带。） */
        var _lines = [];
        _lines.push('【普通对话任务】你是一个普通对话助手，没有任何预设角色。请独立完成下方任务，给出你的判断。');
        _lines.push('');
        _lines.push('== 任务（用户叮嘱） ==');
        _lines.push(_note);
        if (_firstQ) { _lines.push(''); _lines.push('== 原对话首问（源头） =='); _lines.push(_firstQ.slice(0, 800)); }
        if (_lastA && _cIdx === 0) { _lines.push(''); _lines.push('== 原对话最近一次回答（供参考） =='); _lines.push(_lastA.slice(0, 1200)); }
        _lines.push('');
        _lines.push('请直接针对任务作答；若有多个同类普通对话并行，保持独立判断，不要假设能看到其他对话的结论。');
        var _prompt = _lines.join('\n');
        setTimeout(function () {
            try {
                if (typeof selfApp.addMsg === 'function') selfApp.addMsg(newChat.el, '（普通对话任务，共 ' + _prompt.length + ' 字）', 'user', newChat.modelId);
                newChat.history.push({ role: 'user', content: _prompt, _plainRound: true });
                Store.addLog('info', newChat.id, 'plain', '普通对话任务已注入并发送');
                selfApp.sendToModel(newChat.el, newChat);
            } catch (e) {
                Store.addLog('error', newChat.id, 'plain', '普通对话任务发送异常: ' + e.message);
            }
        }, 400);
    },

});

