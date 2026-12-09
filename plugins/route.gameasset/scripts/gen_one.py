# -*- coding: utf-8 -*-
"""gen_one.py — i游戏素材·本地单张生成 runner（sd-turbo + diffusers）。

由 route.gameasset 以 tmp/iasset_venv 解释器子进程运行（torch 不进主服务进程）。
模型真源 tmp/models/sd-turbo（fp16 权重已在盘，2026-12-05 本地轨验证通过）。
参数照 sd-turbo 蒸馏模型惯例：steps 1~4、guidance_scale=0.0。
用法：
  python gen_one.py --prompt "..." --outdir <dir> --name <job>
                    [--seed N] [--steps 4] [--width 512] [--height 512] [--negative "..."]
产物：<outdir>/<name>.png + 同名 .json sidecar（prompt/seed/steps/track…）
"""
import argparse
import json
import os
import random
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.normpath(os.path.join(_HERE, '..', '..', '..'))
MODEL_DIR = os.path.join(_ROOT, 'tmp', 'models', 'sd-turbo')

# 【嵌入式解释器兼容】主 python 为 python311._pth 隔离模式，环境变量(PYTHONPATH)被无视；
# venv(iasset_venv) 的 diffusers/transformers 需在脚本内显式注入 sys.path（置于最前，
# 优先于主 site-packages；torch/numpy/Pillow 用主解释器 cu121 版，venv 未装不冲突）。
_VENV_SP = os.path.join(_ROOT, 'tmp', 'iasset_venv', 'Lib', 'site-packages')
if os.path.isdir(_VENV_SP) and _VENV_SP not in sys.path:
    sys.path.insert(0, _VENV_SP)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--prompt', required=True)
    ap.add_argument('--outdir', required=True)
    ap.add_argument('--name', required=True)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--steps', type=int, default=4)
    ap.add_argument('--width', type=int, default=512)
    ap.add_argument('--height', type=int, default=512)
    ap.add_argument('--negative', default='')
    args = ap.parse_args()

    if not os.path.isdir(MODEL_DIR):
        print('model missing: %s' % MODEL_DIR, file=sys.stderr)
        sys.exit(2)
    os.makedirs(args.outdir, exist_ok=True)

    import torch
    from diffusers import StableDiffusionPipeline

    use_cuda = torch.cuda.is_available()
    dtype = torch.float16 if use_cuda else torch.float32
    # 权重文件名为 *.fp16.safetensors（variant=fp16）；cpu 时以 float32 加载同批文件（自动升精度）
    pipe = StableDiffusionPipeline.from_pretrained(MODEL_DIR, torch_dtype=dtype, variant='fp16')
    pipe = pipe.to('cuda' if use_cuda else 'cpu')
    if not use_cuda:
        pipe.enable_attention_slicing()

    seed = args.seed if args.seed and args.seed > 0 else random.randint(1, 2 ** 31 - 1)
    dev = 'cuda' if use_cuda else 'cpu'
    gen = torch.Generator(device=dev).manual_seed(seed)
    t0 = time.time()
    img = pipe(prompt=args.prompt,
               negative_prompt=(args.negative or None),
               num_inference_steps=max(1, args.steps),
               guidance_scale=0.0,           # sd-turbo 惯例
               width=args.width, height=args.height,
               generator=gen).images[0]
    out = os.path.join(args.outdir, args.name + '.png')
    img.save(out)
    meta = {'prompt': args.prompt, 'negative': args.negative, 'seed': seed,
            'steps': args.steps, 'width': args.width, 'height': args.height,
            'track': 'local', 'model': 'sd-turbo', 'device': dev,
            'seconds': round(time.time() - t0, 1), 'ts': int(time.time() * 1000)}
    with open(os.path.join(args.outdir, args.name + '.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print('OK %s seed=%s %.1fs dev=%s' % (out, seed, meta['seconds'], dev))


if __name__ == '__main__':
    main()
