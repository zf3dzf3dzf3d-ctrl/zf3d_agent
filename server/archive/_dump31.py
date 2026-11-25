# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
t = io.open(r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\server\_served_index.html', encoding='utf-8', errors='ignore').read()
# 找所有 button / 带 id 的左上元素
for m in re.finditer(r'<(?:button|div|span)[^>]*id="[^"]*"[^>]*>', t):
    print(m.group(0)[:200])
