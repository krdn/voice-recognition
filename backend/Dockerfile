FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/appuser

WORKDIR /app

# 의존성 먼저 설치 (캐시 활용)
COPY pyproject.toml .
RUN pip install --no-cache-dir .

# 비루트 실행 계정 및 기본 디렉터리 생성 (UID/GID 10001)
RUN groupadd --gid 10001 appgroup \
    && useradd --uid 10001 --gid 10001 --create-home --home-dir /home/appuser --shell /usr/sbin/nologin appuser \
    && mkdir -p /app/uploads \
    && chown -R 10001:10001 /app /home/appuser

COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod 0755 /docker-entrypoint.sh

COPY --chown=10001:10001 . .

EXPOSE 8000

USER 10001:10001

CMD ["/docker-entrypoint.sh"]
