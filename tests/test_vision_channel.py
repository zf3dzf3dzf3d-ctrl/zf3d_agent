# -*- coding: utf-8 -*-
"""vision_channel 单元自测（第8组 M1 · alpha）"""
import io
import sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, 'server/engines/common')
import os
import tempfile

import vision_channel as vc

fails = []


def check(name, cond):
    print(('PASS' if cond else 'FAIL'), name)
    if not cond:
        fails.append(name)


# 1. 探测
for m in ('gpt-4o-mini', 'claude-sonnet-4-5', 'glm-4v-flash', 'glm-4.5v', 'qwen2.5-vl-72b',
          'gemini-2.5-pro', 'doubao-seed-1-6-vision', 'kimi-latest', 'o3'):
    ok, why = vc.model_supports_vision(m)
    check('vision-yes %s (%s)' % (m, why), ok)
for m in ('deepseek-chat', 'deepseek-reasoner', 'deepseek-v3', 'qwen-max', 'glm-4-flash', 'o1-mini',
          'gpt-3.5-turbo', 'doubao-pro-32k', 'moonshot-v1-8k'):
    ok, why = vc.model_supports_vision(m)
    check('vision-no %s (%s)' % (m, why), not ok)
check('vision-unknown empty', vc.model_supports_vision('') == (False, 'empty-model'))
ok, why = vc.model_supports_vision('some-unknown-model-x')
check('vision-unknown model', (not ok) and why == 'unknown')

# 2. 规范化三形态
tmpd = tempfile.mkdtemp(prefix='vc_test_')
p1 = os.path.join(tmpd, 'a.png')
open(p1, 'wb').write(b'\x89PNG\r\n\x1a\n' + b'0' * 100)
norm, errs = vc.normalize_images([p1, 'https://x.com/a.jpg', 'data:image/png;base64,AAAA'])
check('norm-3forms 3 entries', len(norm) == 3)
check('norm-3forms kinds', [e['kind'] for e in norm] == ['file', 'url', 'dataurl'])
check('norm-3forms no err', errs == [])

norm, errs = vc.normalize_images(['/not/exist/x.png'])
check('norm-badpath err visible', len(errs) == 1 and '无法识别' in errs[0])
norm, errs = vc.normalize_images('not-a-url')
check('norm-garbage err visible', len(errs) == 1)
norm, errs = vc.normalize_images([{'path': p1}, {'url': 'https://y.com/b.png'}, 42])
check('norm-mixed err', len(norm) == 2 and len(errs) == 1)

# 3. b64 打包
p2 = os.path.join(tmpd, 'b.jpg')
open(p2, 'wb').write(b'\xff\xd8\xff' + b'q' * 200)
b, mime, err = vc.load_image_b64({'kind': 'file', 'path': p1})
check('b64 file png', err == '' and b.startswith('iVBOR') and mime == 'image/png')
b, mime, err = vc.load_image_b64({'kind': 'file', 'path': p2})
check('b64 file jpg mime-correct', err == '' and mime == 'image/jpeg')
b, mime, err = vc.load_image_b64({'kind': 'dataurl', 'data': 'data:image/png;base64,QUJD'})
check('b64 dataurl', err == '' and b == 'QUJD' and mime == 'image/png')
b, mime, err = vc.load_image_b64({'kind': 'file', 'path': os.path.join(tmpd, 'none.png')})
check('b64 missing file err', err != '')
b, mime, err = vc.load_image_b64({'kind': 'url', 'url': 'https://x.com'})
check('b64 url-kind err', err != '')

# 4. 占位与报告
ph = vc.build_placeholder_text('解析失败', 'bad data')
check('placeholder text', '解析失败' in ph and '图片占位' in ph)
rep = vc.vision_report(2, ['err1'])
check('report', '[vision] 2 张图' in rep and '[vision-error] err1' in rep)
rep0 = vc.vision_report(0, [])
check('report-empty', rep0 == '')

print()
print('RESULT:', 'ALL PASS' if not fails else ('FAILS: %s' % fails))
sys.exit(0 if not fails else 1)
