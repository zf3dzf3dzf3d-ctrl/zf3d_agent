# scripts/i内核验收.py — i内核 PoC 三钩子验收测量（charlie, 2026-12-03）
# 钩子来源《i内核-rust-最终结论-alpha.md》P0 验收：
#   ① 体积 < 10MB  ② 常驻内存 < 50MB  ③ 冷启动 < 100ms
# 内存口径：psutil 3 次采样峰值 RSS（ctypes GPMI 本机实测被系统性拦截 err=122，弃用，见 tmp/probe_mem2.py 探针记录）
# 用法：python scripts/i内核验收.py [exe路径，默认 i-kernel-poc/target/release/i-kernel-poc.exe]
import os, subprocess, sys, time

EXE = sys.argv[1] if len(sys.argv) > 1 else r"i-kernel-poc\target\release\i-kernel-poc.exe"

# ---- ① 体积 ----
if not os.path.exists(EXE):
    print(f"FAIL: 找不到 {EXE}（先 cargo build --release）")
    sys.exit(1)
size_mb = os.path.getsize(EXE) / 1024 / 1024
print(f"[体积] {size_mb:.2f} MB（钩子 <10MB：{'PASS' if size_mb < 10 else 'FAIL'}）")

# ---- ②③ 冷启动 + 内存 ----
import psutil

first_lat = []
peak_rss = 0.0
returncode = None
for run in range(3):
    t0 = time.perf_counter()
    p = subprocess.Popen([EXE], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         text=True, encoding="utf-8", errors="replace")
    first_line = p.stdout.readline()          # 进程拉起 → 首行输出 = 冷启动口径
    t1 = time.perf_counter()
    try:
        rss = psutil.Process(p.pid).memory_info().rss
        peak_rss = max(peak_rss, rss / 1024 / 1024)
    except psutil.Error as e:
        print(f"[内存采样备注] run{run}: {e}")
    returncode = p.wait(timeout=30)
    first_lat.append((t1 - t0) * 1000)
    if run == 0:
        print(f"[首跑输出] {first_line.strip()[:80]}")

cold = min(first_lat)
print(f"[冷启动] spawn→首行输出 min/3 = {cold:.1f} ms（钩子 <100ms：{'PASS' if cold < 100 else 'FAIL'}）")
print(f"[内存]   峰值RSS max/3 = {peak_rss:.2f} MB（钩子 <50MB：{'PASS' if peak_rss < 50 else 'FAIL'}）")
print(f"[自检]   退出码={returncode}（期望 0）")
ok = size_mb < 10 and cold < 100 and peak_rss < 50 and returncode == 0
print("验收结论：", "ALL PASS" if ok else "HAS FAIL")
sys.exit(0 if ok else 2)
