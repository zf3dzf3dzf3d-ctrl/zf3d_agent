// ========== edit_symbol.js - 工具定义 ==========
// 编辑精度攻坚二期 F4（2026-12-05 bravo）：Python def/class 结构化编辑
// schema 字段与 tools/coding/backend/edit_symbol.py handle() 参数一一对应
module.exports = {
    name: 'edit_symbol',
    description: 'Python def/class 结构化编辑（AST 定位，整块操作）：replace=整体替换目标函数/类（含 decorator）；delete=删除；append=往类尾追加方法。替换前双重语法预校验（new_code 本体 + 改后整文件），语法错误拒绝落盘绝不破坏代码。定位失败/同名多义时报现有符号清单辅助定位。适合重命名函数体、删函数、加方法——不用数行号。',
    parameters: {
        type: 'object',
        properties: {
            path: {
                type: 'string',
                description: '（必填）目标 .py 文件路径（单文件操作）'
            },
            operation: {
                type: 'string',
                description: '（必填）replace=整体替换 / delete=删除 / append=追加类成员方法',
                enum: ['replace', 'delete', 'append']
            },
            symbol: {
                type: 'string',
                description: '（必填）目标 def/class 名称（如 target_fn / MyClass）'
            },
            new_code: {
                type: 'string',
                description: 'replace/append 时必填：新代码块（replace 传完整新 def/class；append 传新方法体，自动继承类内缩进）'
            },
            kind: {
                type: 'string',
                description: '（可选）function/class 过滤（同名函数与类并存时消歧）',
                enum: ['function', 'class']
            }
        },
        required: ['path', 'operation', 'symbol']
    }
};
