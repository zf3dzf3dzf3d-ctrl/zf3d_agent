# -*- coding: utf-8 -*-
"""bravo·FLUX 线·体积侦察：经 HF API 查 FLUX.1-schnell 真实文件体积（只读，无下载）"""
import json
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def get_json(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def probe_repo(repo_id):
    base = "https://hf-mirror.com"
    url = "%s/api/models/%s?blobs=true&files_metadata=true" % (base, repo_id)
    try:
        d = get_json(url)
    except Exception as e:
        print(repo_id, "API FAIL:", e)
        return None
    total = 0
    big = []
    for s in d.get("siblings", []):
        sz = s.get("size") or 0
        total += sz
        if sz >= 100 * 2**20:
            big.append((sz, s["rfilename"]))
    print("== %s  TOTAL=%.2fGB ==" % (repo_id, total / 2**30))
    for sz, name in sorted(big, reverse=True):
        print("  %6.2fGB  %s" % (sz / 2**30, name))
    return total


probe_repo("black-forest-labs/FLUX.1-schnell")
probe_repo("lllyasviel/flux1-schnell-fp8")
probe_repo("Kijai/flux-fp8")
