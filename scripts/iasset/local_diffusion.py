# -*- coding: utf-8 -*-
"""local_diffusion.py — 本地扩散模型 2D 游戏素材生图器（iasset 轨道·alpha 2026-12-05）

完全本地推理：diffusers + torch CUDA（3090），无任何云端 API。
模型经 hf-mirror 一次性下载缓存（见 tmp/iasset_wheels/dl_model.py），之后离线可用。

依赖解析（嵌入式 python 注意）：本脚本头部强制把 tmp/iasset_venv/Lib/site-packages
前置进 sys.path——旧版宇宙（diffusers 0.32.2 / transformers 4.46.3 / hub 0.27.1）
shadow 系统新版（transformers 5.26），torch 2.5.1+cu121 直接复用系统包。

用法:
  python\python.exe scripts\iasset\local_diffusion.py gen --prompt "..." --out out.png [--steps 4] [--size 512] [--seed 42] [--turbo]
  python\python.exe scripts\iasset\local_diffusion.py info        # 查看模型与依赖状态
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VENV_SP = os.path.join(ROOT, "tmp", "iasset_venv", "Lib", "site-packages")
if os.path.isdir(VENV_SP) and VENV_SP not in sys.path:
    sys.path.insert(0, VENV_SP)

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
os.environ.setdefault("HF_HOME", os.path.join(ROOT, "tmp", "hf_home"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")  # 模型已在本地后强制离线，避免联网探测拖慢加载

MODEL_HINT = os.path.join(ROOT, "tmp", "iasset_wheels", "model_path.txt")


def _resolve_model():
    """返回 (repo_id, local_path)。优先用 dl_model.py 记录的快照路径。"""
    if os.path.isfile(MODEL_HINT):
        lines = open(MODEL_HINT, encoding="utf-8").read().splitlines()
        if len(lines) >= 2 and os.path.isdir(lines[1]):
            return lines[0], lines[1]
    return None, None


def cmd_info():
    import torch
    repo, path = _resolve_model()
    print("torch", torch.__version__, "| cuda", torch.cuda.is_available(),
          "| gpu", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "-")
    import diffusers, transformers
    print("diffusers", diffusers.__version__, "| transformers", transformers.__version__)
    print("model:", repo or "(未下载)", "->", path or "-")
    if path:
        n = sum(len(f) for _, _, f in os.walk(path))
        print("snapshot files:", n)
    return 0


def _load_pipeline(local_path):
    import torch
    from diffusers import StableDiffusionPipeline, AutoencoderKL
    from diffusers.schedulers import LMSDiscreteScheduler, DPMSolverMultistepScheduler

    dtype = torch.float16
    # vae 一律 fp32，规避 SD 系 fp16 VAE 的黑块伪影（nan 焦点）
    vae = AutoencoderKL.from_pretrained(local_path, subfolder="vae", torch_dtype=torch.float32)
    is_turbo = "sd-turbo" in local_path.replace("\\", "/").lower() or "sd-turbo" in open(MODEL_HINT, encoding="utf-8").readline().lower()
    pipe = StableDiffusionPipeline.from_pretrained(
        local_path, torch_dtype=dtype, vae=vae,
        safety_checker=None, requires_safety_checker=False,  # 本地素材工具，省显存且避免误杀
    )
    if is_turbo:
        pipe.scheduler = LMSDiscreteScheduler.from_config(pipe.scheduler.config)
    else:
        pipe.scheduler = DPMSolverMultistepScheduler.from_config(pipe.scheduler.config)
    pipe = pipe.to("cuda")
    return pipe, is_turbo


def cmd_gen(args):
    import torch
    repo, path = _resolve_model()
    if not path:
        print("模型未就绪：先运行 tmp\\iasset_wheels\\dl_model.py", file=sys.stderr)
        return 2
    pipe, is_turbo = _load_pipeline(path)
    turbo = args.turbo or is_turbo
    steps = args.steps or (2 if turbo else 24)
    guidance = 0.0 if turbo else (args.guidance or 7.0)
    gen = torch.Generator("cuda").manual_seed(args.seed)
    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    kwargs = dict(num_inference_steps=steps, guidance_scale=guidance, generator=gen)
    if args.negative:
        kwargs["negative_prompt"] = args.negative
    img = pipe(args.prompt, width=args.size, height=args.size, **kwargs).images[0]
    img.save(args.out)
    print(f"[gen] OK {args.out} | model={os.path.basename(repo or '')} steps={steps} cfg={guidance} seed={args.seed} size={args.size}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="iasset local diffusion (fully offline)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info")
    g = sub.add_parser("gen")
    g.add_argument("--prompt", required=True)
    g.add_argument("--out", required=True)
    g.add_argument("--steps", type=int, default=None)
    g.add_argument("--size", type=int, default=512)
    g.add_argument("--seed", type=int, default=42)
    g.add_argument("--guidance", type=float, default=None)
    g.add_argument("--negative", default=None)
    g.add_argument("--turbo", action="store_true")
    args = ap.parse_args()
    if args.cmd == "info":
        sys.exit(cmd_info())
    sys.exit(cmd_gen(args))


if __name__ == "__main__":
    main()
