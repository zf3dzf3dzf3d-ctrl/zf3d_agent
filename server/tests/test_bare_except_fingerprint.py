# -*- coding: utf-8 -*-
"""回归测试：裸吞护栏白名单 v2 指纹键机制（2026-12-01 bravo 值守轮固化）

覆盖三条行为契约：
  1. 漂移免疫：文件上部增删行，同一裸吞 handler 的指纹键不变
  2. 序号区分：同文件相同内容的裸吞按出现顺序编 #0/#1/...，互不冒充
  3. 内容敏感：handler 内容变化 → 指纹变化（真改动不会被旧指纹豁免）
挂载：check_all.bat（提交前门禁链）
"""
import os
import sys
import tempfile

TOOLS = os.path.join(os.path.dirname(__file__), "..", "tools")
sys.path.insert(0, TOOLS)

from check_bare_except import _fp_key, find_swallows  # noqa: E402

SRC_HEAD = (
    "def keeper():\n"
    "    try:\n"
    "        work()\n"
    "    except OSError:\n"
    "        pass\n"
)
SRC_PADDED = "def pad():\n    return 1\n\n\n" + SRC_HEAD   # 上部垫 4 行


def _collect(src: str):
    with tempfile.NamedTemporaryFile(
            "w", suffix=".py", encoding="utf-8", delete=False) as tf:
        tf.write(src)
        path = tf.name
    try:
        found = find_swallows(path)
    finally:
        os.unlink(path)
    return found


def main() -> int:
    # 1) 漂移免疫：增行前后指纹键完全一致
    k_head = _fp_key("demo.py", _collect(SRC_HEAD))
    k_pad = _fp_key("demo.py", _collect(SRC_PADDED))
    assert k_head == k_pad, f"指纹应漂移免疫: {k_head} != {k_pad}"

    # 2) 序号区分：同内容两连写 → #0/#1
    twin = _collect(SRC_HEAD + "\n\n" + SRC_HEAD)
    k_twin = _fp_key("demo.py", twin)
    assert len(k_twin) == 2 and k_twin[0].endswith("#0") \
        and k_twin[1].endswith("#1"), f"同内容应按序编号: {k_twin}"
    assert k_twin[0].split("#")[0] == k_twin[1].split("#")[0], "同内容指纹主体应相同"

    # 3) 内容敏感：pass 改成带痕迹的日志行 → 指纹变化且不再判裸吞
    traced = SRC_HEAD.replace("        pass\n",
                              "        log.debug('swallow')\n")
    found_traced = _collect(traced)
    assert found_traced == [], "带日志痕迹不应判裸吞"
    k_diff = _fp_key("demo.py", _collect(
        SRC_HEAD.replace("except OSError:", "except KeyError:")))
    assert k_diff[0].split("#")[0] != k_head[0].split("#")[0], \
        "捕获类型变化指纹应变化"

    print("[PASS] test_bare_except_fingerprint：漂移免疫/序号区分/内容敏感 三契约通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
