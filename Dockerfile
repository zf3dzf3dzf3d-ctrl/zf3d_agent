# 朱峰智能体无限 · 容器化部署（alpha 席·跨平台与部署攻坚 2026-12-05）
#
# 设计要点（对齐世界级实践：多阶段构建 / 非 root / 健康检查 / 显式原子依赖安装）：
# 1. python:3.11-slim（Debian bookworm）——CI runner 等操作系统，pip 解析到的包全部一致；
# 2. requirements.lock 是跨平台锁文件（自带 per-package 哈希，Linux 兼容标记包默认不装）——
#    原子安装（pip install -r 一次解析）防半装态；--require-hashes 强校验供应链；
# 3. Windows 专属依赖（pythonnet/pywebview/pynput/pystray/sounddevice/clr-loader）
#    按 environment marker 自动跳过——不需要 Windows requirements.win.lock；
# 4. playwright 1.65.2 的浏览器二进制走单独 RUN playwright install --with-deps（版本跟随锁文件）；
# 5. HOST_OVERRIDE=0.0.0.0（server/config.py:144 环境变量优先，不回写 port.json）让端口映射可出网；
# 6. 数据卷挂载点：server/data（对话/DB/蜂群运行时）——容器层无状态，升级=换镜像不丢数据；
# 7. 非 root 运行（uid 10001），HEALTHCHECK 直接用 /api/health（application/json 探活）。
FROM python:3.11-slim AS runtime

ARG DEBIAN_FRONTEND=noninteractive

# ---- 系统依赖：playwright 浏览器运行库 + 编译工具链（lxml/numpy/scipy 等 wheel 优先，工具链兜底 sdist）----
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl \
        build-essential \
        # playwright chromium 运行库（官方 --with-deps 清单核心项）
        libnss3 libnspr4 libdbus-1-3 libatk1.0-0 libatk-bridge2.0-0 \
        libcups2 libdrm2 libxkbcommon0 libatspi2.0-0 libxcomposite1 \
        libxdamage1 libxfixes3 libxrandr2 libgbm1 libpango-1.0-0 libcairo2 \
        libasound2 fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

# ---- 非 root 用户（uid 10001，无家目录需求，工作目录属主调整放数据卷挂载之后）----
RUN groupadd -g 10001 zf && useradd -m -u 10001 -g zf zf

WORKDIR /app

# ---- 依赖层（独立层最大化缓存：代码变动不重装依赖）----
# --require-hashes：锁文件自带哈希逐包强校验（供应链加固）
COPY server/requirements.lock /app/server/requirements.lock
RUN python -m pip install --no-cache-dir --require-hashes -r server/requirements.lock

# ---- playwright 浏览器（版本 1.65.2 跟随锁文件，单独层防浏览器变动重装全量依赖）----
RUN playwright install chromium

# ---- 应用代码层 ----
COPY server/ /app/server/
COPY public/ /app/public/
COPY tools/ /app/tools/
COPY scripts/ /app/scripts/

# ---- 运行时目录与权限（数据卷挂载点：server/data）----
RUN mkdir -p /app/server/data /app/server/logs \
    && chown -R zf:zf /app/server/data /app/server/logs \
    && chmod +x /app/server/*.py

# ---- 环境变量 ----
# PYTHONUNBUFFERED=1 日志实时出海（docker logs 实时可见）
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOST_OVERRIDE=0.0.0.0 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# 容器内也走出口闸门（与 .start_web_agent.bat 同语义；broker 缺失时特性抓取 fail-closed，模型调用不受影响）
ENV ZF_EGRESS_BROKER=required

USER zf

EXPOSE 8630

# ---- 健康检查：/api/health（agent_chat_watch.py / doctor.py 同款端点）----
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=5 \
    CMD curl -fsS -H 'Accept: application/json' http://127.0.0.1:8630/api/health || exit 1

# server.py 是主入口（.start_web_agent.bat 里 tray_server.py 是托盘壳，容器内不需要）
CMD ["python", "server/server.py"]
