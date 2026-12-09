import struct, json, os
from util_log import get_logger

log = get_logger('list_asar')
ZCODE_ASAR = os.path.join(os.environ.get('ProgramFiles', 'C:' + os.sep + 'Program Files'),
                          'ZCode', 'resources', 'app.asar')
d = open(ZCODE_ASAR, 'rb').read()
hl, hsize = struct.unpack('<II', d[4:12])
raw = d[16:16+hl]
s = raw.decode('utf-8', 'ignore')
s = s[: s.rindex('}') + 1]
hdr = json.loads(s)
def walk(node, p=''):
    if 'files' in node:
        for k, v in node['files'].items():
            walk(v, p + '/' + k)
    else:
        if p.endswith(('.html', '.js', '.css')) and node.get('size', 0) < 300000:
            log.info(p)
walk(hdr)
