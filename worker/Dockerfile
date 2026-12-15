FROM nvidia/cuda:12.4.1-runtime-ubuntu22.04

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# 시스템 패키지 설치
RUN apt-get update && apt-get install -y \
    software-properties-common \
    && add-apt-repository ppa:deadsnakes/ppa \
    && apt-get update && apt-get install -y \
    python3.12 python3.12-venv python3.12-dev ffmpeg git curl \
    && update-alternatives --install /usr/bin/python3 python3 /usr/bin/python3.12 1 \
    && rm -rf /var/lib/apt/lists/*

# pip 설치 (get-pip.py 사용)
RUN curl -sS https://bootstrap.pypa.io/get-pip.py | python3.12

WORKDIR /app

# PyTorch 먼저 설치 (CUDA 12.4)
RUN pip install --no-cache-dir torch torchaudio --index-url https://download.pytorch.org/whl/cu124

# whisperx 및 의존성 설치
RUN pip install --no-cache-dir whisperx

# 나머지 의존성 설치
RUN pip install --no-cache-dir \
    redis>=5.0.0 \
    "sqlalchemy[asyncio]>=2.0.0" \
    asyncpg>=0.30.0 \
    httpx>=0.27.0 \
    pydantic-settings>=2.0.0

# 비루트 실행 계정 및 모델 캐시 디렉토리 구성 (UID/GID 10001)
ENV HOME=/home/appuser \
    XDG_CACHE_HOME=/home/appuser/.cache \
    HF_HOME=/home/appuser/.cache/huggingface \
    TORCH_HOME=/home/appuser/.cache/torch

RUN groupadd --gid 10001 appgroup \
    && useradd --uid 10001 --gid 10001 --create-home --home-dir /home/appuser --shell /usr/sbin/nologin appuser \
    && mkdir -p /home/appuser/.cache/huggingface /home/appuser/.cache/torch /app/uploads \
    && chown -R 10001:10001 /home/appuser /app

COPY --chown=10001:10001 . .

USER 10001:10001

CMD ["python3", "-m", "app.main"]
