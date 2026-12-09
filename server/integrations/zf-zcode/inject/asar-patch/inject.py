# -*- coding: utf-8 -*-
import io, sys, os
from util_log import get_logger

log = get_logger('inject')
# 【盘符治理 2026-12-05 alpha】工作区与 ZCode 安装位可移植化：env 覆盖优先，默认值跟随环境变量惯例
TMP = os.environ.get('ZF_ZCODE_TMP', 'F:' + os.sep + 'zf-asar-tmp')
ZCODE_APP_ASAR = os.path.join(os.environ.get('ProgramFiles', 'C:' + os.sep + 'Program Files'),
                              'ZCode', 'resources', 'app.asar')
h = os.path.join(TMP, 'app', 'out', 'renderer', 'index.html')
snip_path = os.path.join(TMP, 'zf-inject-snippet.html')
s = io.open(h, encoding='utf-8').read()
if 'zf-fab' in s:
    log.info('ALREADY_INJECTED')
    sys.exit(0)
snip = io.open(snip_path, encoding='utf-8').read()
assert s.count('</body>') == 1, 'body tag count: %d' % s.count('</body>')
s2 = s.replace('</body>', snip + '\n  </body>')
io.open(h, 'w', encoding='utf-8').write(s2)
check = io.open(h, encoding='utf-8').read()
log.info('%s %s', 'INJECTED_OK', 'zf-fab' in check)
