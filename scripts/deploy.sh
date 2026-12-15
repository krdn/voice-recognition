#!/usr/bin/env bash
# 운영 서버(192.168.0.5) 배포 스크립트
set -euo pipefail

REMOTE_HOST="gon@192.168.0.5"
REMOTE_DIR="/home/gon/projects/ai/voice-recognition"
IMAGE_PIN_OVERRIDE="/home/gon/operations/docker-fix-20260919/voice-image-pin.yml"
APP_UID_GID="10001:10001"

run_remote() {
    {
        printf 'set -euo pipefail\n'
        printf 'remote_dir=%q\n' "$REMOTE_DIR"
        printf 'pin_override=%q\n' "$IMAGE_PIN_OVERRIDE"
        printf 'app_uid_gid=%q\n' "$APP_UID_GID"
        printf '%s\n' "$1"
    } | ssh "$REMOTE_HOST" 'bash -s'
}

echo "=== Voice Recognition Service 배포 ==="

# 1. 원격 서버에 프로젝트 디렉터리 확인/생성
echo "[1/6] 원격 서버 디렉터리 준비..."
run_remote "mkdir -p \"\$remote_dir\""

# 2. 소스 코드 동기화 (uploads/ 디렉터리 자체를 제외해 10001:10001 소유권 메타데이터 충돌/EPERM 방지)
echo "[2/6] 소스 코드 동기화..."
rsync -avz \
    --exclude='.venv' \
    --exclude='node_modules' \
    --exclude='__pycache__' \
    --exclude='.next' \
    --exclude='.pytest_cache' \
    --include='.env.example' \
    --exclude='.env' \
    --exclude='.env.*' \
    --exclude='.git' \
    --exclude='uploads/' \
    --exclude='.claude' \
    -e ssh ./ "$REMOTE_HOST:$REMOTE_DIR/"

# 3. .env 파일 및 uploads 비루트(10001:10001) 소유권 사전 점검
echo "[3/6] .env 파일 및 uploads 소유권($APP_UID_GID) 점검..."
run_remote "
if [ ! -f \"\$remote_dir/.env\" ]; then
    echo '.env 파일이 없습니다. .env.example에서 복사합니다.'
    cp \"\$remote_dir/.env.example\" \"\$remote_dir/.env\"
    chmod 600 \"\$remote_dir/.env\"
    echo '⚠️  .env 파일의 비밀번호와 SECRET_KEY를 반드시 변경한 뒤 재실행하세요!' >&2
    exit 1
fi

mkdir -p \"\$remote_dir/uploads\"

current_owner=\$(stat -c '%u:%g' \"\$remote_dir/uploads\")
if [ \"\$current_owner\" != \"\$app_uid_gid\" ]; then
    if sudo -n chown -R \"\$app_uid_gid\" \"\$remote_dir/uploads\" 2>/dev/null; then
        echo \"uploads 디렉터리 소유권을 \$app_uid_gid 로 자동 정렬했습니다.\"
    else
        echo \"❌ 오류: \$remote_dir/uploads 소유권이 비루트 컨테이너 계정(\$app_uid_gid)과 일치하지 않습니다 (현재: \$current_owner).\" >&2
        echo \"voice-api(\$app_uid_gid) 업로드 실패를 방지하기 위해 원격 서버에서 아래 명령을 먼저 실행하십시오:\" >&2
        echo \"  sudo chown -R \$app_uid_gid \$remote_dir/uploads\" >&2
        echo \"기존 whisperx_cache 볼륨이 있는 경우 함께 정렬하십시오:\" >&2
        echo \"  CACHE_VOL=\\\$(docker volume ls --format '{{.Name}}' | grep -E '(^|_)whisperx_cache\\\$' | head -n1); [ -n \\\"\\\$CACHE_VOL\\\" ] && docker run --rm -v \\\"\\\${CACHE_VOL}:/cache\\\" alpine:3.20 chown -R \$app_uid_gid /cache\" >&2
        exit 1
    fi
fi
"

# 4. Docker Compose 빌드 + 배포 (GPU 서비스 제외, 운영 digest 핀 override 자동 병용)
echo "[4/6] DB + Redis + API + Frontend 빌드 및 배포..."
run_remote "
cd \"\$remote_dir\"
compose_args=(-f docker-compose.yml)
if [ -f \"\$pin_override\" ]; then
    compose_args+=(-f \"\$pin_override\")
fi
docker compose \"\${compose_args[@]}\" up -d --build voice-postgres voice-redis voice-api voice-frontend
"

# 5. 루프백 헬스체크 (API 127.0.0.1:8200 & Frontend 127.0.0.1:3200, 실패 은폐 금지)
echo "[5/6] API 및 Frontend 루프백 헬스체크 확인..."
run_remote "
api_ok=0
fe_ok=0
for _ in \$(seq 1 15); do
    if curl -sf http://127.0.0.1:8200/health >/dev/null; then
        api_ok=1
    fi
    if curl -sfI http://127.0.0.1:3200 >/dev/null; then
        fe_ok=1
    fi
    if [ \"\$api_ok\" -eq 1 ] && [ \"\$fe_ok\" -eq 1 ]; then
        break
    fi
    sleep 2
done

if [ \"\$api_ok\" -ne 1 ] || [ \"\$fe_ok\" -ne 1 ]; then
    echo \"❌ 헬스체크 실패 (api_ok=\$api_ok, fe_ok=\$fe_ok). 컨테이너 로그를 확인하고 필요 시 백업 Compose로 롤백하십시오:\" >&2
    echo \"  cd \$remote_dir && docker compose ps && docker compose logs --tail=50 voice-api voice-frontend\" >&2
    exit 1
fi
"

echo "[6/6] 배포 및 루프백 헬스체크 완료!"
echo ""
echo "=== 서비스 URL ==="
echo "Public:   https://voice.krdn.kr"
echo "API:      http://127.0.0.1:8200 (호스트 루프백 전용)"
echo "Frontend: http://127.0.0.1:3200 (호스트 루프백 전용)"
echo ""
echo "=== GPU 서비스 (voice-worker 별도 실행 안내) ==="
echo "1) 최초 1회 기존 whisperx_cache 볼륨 소유권($APP_UID_GID) 이전:"
echo "   ssh $REMOTE_HOST \"CACHE_VOL=\\\$(docker volume ls --format '{{.Name}}' | grep -E '(^|_)whisperx_cache\\\$' | head -n1); [ -n \\\"\\\$CACHE_VOL\\\" ] && docker run --rm -v \\\"\\\${CACHE_VOL}:/cache\\\" alpine:3.20 chown -R $APP_UID_GID /cache\""
echo "2) NVIDIA Container Toolkit 환경에서 voice-worker 빌드·기동 (override 파일 존재 시 자동 병용):"
echo "   ssh $REMOTE_HOST \"set -euo pipefail; cd '$REMOTE_DIR'; args=(-f docker-compose.yml); [ -f '$IMAGE_PIN_OVERRIDE' ] && args+=(-f '$IMAGE_PIN_OVERRIDE'); docker compose \\\"\\\${args[@]}\\\" up -d --build voice-worker\""
