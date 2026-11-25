# -*- coding: utf-8 -*-
# 一次性销案脚本：server/_*.py (28) + 根目录 a.indexOf(v) 移入 zf-trash（可恢复）
import glob, os, shutil
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
trash = os.path.join(root, 'zf-trash')
os.makedirs(trash, exist_ok=True)
moved, skipped = [], []
for f in glob.glob(os.path.join(root, 'server', '_*.py')):
    dst = os.path.join(trash, 'server_' + os.path.basename(f))
    if os.path.exists(dst):
        skipped.append(os.path.basename(f)); continue
    shutil.move(f, dst); moved.append('server/' + os.path.basename(f))
stray = os.path.join(root, 'a.indexOf(v)')
if os.path.exists(stray):
    dst = os.path.join(trash, 'a.indexOf(v)')
    if not os.path.exists(dst):
        shutil.move(stray, dst); moved.append('a.indexOf(v)')
    else:
        os.remove(stray); moved.append('a.indexOf(v) [dup->del]')
remain = glob.glob(os.path.join(root, 'server', '_*.py'))
print('moved=%d skipped=%d remain=%d' % (len(moved), len(skipped), len(remain)))
print('\n'.join(moved))
