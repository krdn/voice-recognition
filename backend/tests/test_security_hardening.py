"""보안 하드닝 회귀 테스트: Compose·Dockerfile·.dockerignore 최소 권한 및 포트 정책 검증."""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_SERVICES = {
    "voice-postgres",
    "voice-redis",
    "voice-api",
    "voice-worker",
    "voice-frontend",
}


def _load_compose() -> dict:
    compose_path = REPO_ROOT / "docker-compose.yml"
    assert compose_path.is_file(), "docker-compose.yml 파일이 존재해야 합니다"
    return yaml.safe_load(compose_path.read_text(encoding="utf-8"))


def _final_stage_user(dockerfile_path: Path) -> str | None:
    """멀티스테이지 Dockerfile의 마지막 스테이지에 설정된 USER 값을 반환합니다."""
    current_user: str | None = None
    for raw_line in dockerfile_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        upper = line.upper()
        if upper.startswith("FROM "):
            current_user = None
        elif upper.startswith("USER "):
            current_user = line.split(None, 1)[1].strip()
    return current_user


class TestComposeSecurityHardening:
    """docker-compose.yml 포트 루프백 제한 및 컨테이너 최소 권한 검증."""

    def test_all_services_drop_capabilities_and_disable_new_privileges(self):
        compose = _load_compose()
        services = compose.get("services", {})
        assert set(services.keys()) == EXPECTED_SERVICES

        for name, svc in services.items():
            assert "ALL" in svc.get("cap_drop", []), f"{name}: cap_drop: [ALL] 누락"
            assert (
                "no-new-privileges:true" in svc.get("security_opt", [])
            ), f"{name}: security_opt no-new-privileges:true 누락"

            user = str(svc.get("user", "")).strip()
            assert user, f"{name}: 비루트 user 명시 누락"
            assert user not in {"root", "0", "0:0"}, f"{name}: root 실행 금지 ({user})"

    def test_postgres_and_redis_explicit_users(self):
        services = _load_compose()["services"]
        assert services["voice-postgres"]["user"] == "postgres"
        assert services["voice-redis"]["user"] == "redis"

    def test_redis_exposes_no_host_ports(self):
        redis_svc = _load_compose()["services"]["voice-redis"]
        assert not redis_svc.get("ports"), "voice-redis는 호스트 포트를 노출하면 안 됩니다"

    def test_published_ports_bind_strictly_to_loopback(self):
        services = _load_compose()["services"]
        expected_ports = {
            "voice-postgres": ["127.0.0.1:5437:5432"],
            "voice-api": ["127.0.0.1:8200:8000"],
            "voice-frontend": ["127.0.0.1:3200:3000"],
        }
        for name, svc in services.items():
            ports = svc.get("ports", [])
            for port in ports:
                port_str = str(port)
                assert port_str.startswith(
                    "127.0.0.1:"
                ), f"{name}: 호스트 포트는 127.0.0.1 루프백으로만 바인딩해야 합니다 ({port_str})"
                assert "0.0.0.0" not in port_str, f"{name}: 0.0.0.0 노출 금지 ({port_str})"

        for name, expected in expected_ports.items():
            assert services[name].get("ports") == expected

    def test_init_sql_mounted_readonly_and_worker_cache_nonroot(self):
        services = _load_compose()["services"]
        pg_volumes = [str(v) for v in services["voice-postgres"].get("volumes", [])]
        init_mounts = [v for v in pg_volumes if "init.sql" in v]
        assert init_mounts, "init.sql 마운트가 존재해야 합니다"
        for mount in init_mounts:
            assert mount.endswith(":ro"), f"init.sql 마운트는 읽기 전용(:ro)이어야 합니다 ({mount})"

        worker_volumes = [str(v) for v in services["voice-worker"].get("volumes", [])]
        assert not any(
            "/root/.cache" in v for v in worker_volumes
        ), "voice-worker 캐시가 /root/.cache에 마운트되면 안 됩니다"
        assert "whisperx_cache:/home/appuser/.cache" in worker_volumes


class TestDockerfileAndIgnoreHardening:
    """Dockerfile 비루트 USER 및 .dockerignore 민감 파일 제외 검증."""

    def test_dockerfiles_run_as_non_root(self):
        for rel in ("backend/Dockerfile", "worker/Dockerfile", "frontend/Dockerfile"):
            dockerfile = REPO_ROOT / rel
            assert dockerfile.is_file(), f"{rel} 파일이 존재해야 합니다"
            user = _final_stage_user(dockerfile)
            assert user is not None, f"{rel}: 최종 스테이지에 USER 지시자가 필요합니다"
            assert user not in {"root", "0", "0:0"}, f"{rel}: 비루트 USER여야 합니다 ({user})"

    def test_dockerignore_excludes_sensitive_artifacts(self):
        required_entries = {
            "**/.env*",
            "!**/.env.example",
            "**/*.sql",
            "**/*.dump",
            "uploads/",
        }
        for rel in (
            ".dockerignore",
            "backend/.dockerignore",
            "worker/.dockerignore",
            "frontend/.dockerignore",
        ):
            ignore_file = REPO_ROOT / rel
            assert ignore_file.is_file(), f"{rel} 파일이 존재해야 합니다"
            lines = {
                line.strip()
                for line in ignore_file.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.strip().startswith("#")
            }
            missing = required_entries - lines
            assert not missing, f"{rel}: 필수 제외 패턴 누락 {missing}"
