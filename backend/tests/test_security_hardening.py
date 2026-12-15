"""보안 하드닝 회귀 테스트: Compose·Dockerfile·.dockerignore 최소 권한 및 포트 정책 검증.

DB 연결에 의존하지 않는 순수 정적 검증으로, 오프라인/CI 환경에서 단독 실행 가능합니다.
"""

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_SERVICES = {
    "voice-postgres",
    "voice-redis",
    "voice-api",
    "voice-worker",
    "voice-frontend",
}
EXPECTED_WORKER_CACHE_ENV = {
    "HOME": "/home/appuser",
    "XDG_CACHE_HOME": "/home/appuser/.cache",
    "HF_HOME": "/home/appuser/.cache/huggingface",
    "TORCH_HOME": "/home/appuser/.cache/torch",
}


def _load_compose() -> dict:
    compose_path = REPO_ROOT / "docker-compose.yml"
    assert compose_path.is_file(), "docker-compose.yml 파일이 존재해야 합니다"
    return yaml.safe_load(compose_path.read_text(encoding="utf-8"))


def _normalize_env_map(raw_env: dict | list | None) -> dict[str, str]:
    """Compose environment 블록(dict 또는 KEY=VAL list)을 dict로 정규화합니다."""
    if not raw_env:
        return {}
    if isinstance(raw_env, dict):
        return {str(k): "" if v is None else str(v) for k, v in raw_env.items()}
    result: dict[str, str] = {}
    for item in raw_env:
        key, _, val = str(item).partition("=")
        result[key.strip()] = val.strip()
    return result


def _is_root_identifier(token: str) -> bool:
    """'root', '0', '00' 등 root UID/GID 식별자 여부를 판별합니다."""
    norm = token.strip().lower()
    if not norm or norm == "root":
        return True
    if norm.lstrip("+-").isdigit() and int(norm) == 0:
        return True
    return False


def _assert_non_root_user(user_spec: str | None, context: str) -> None:
    """UID 및(지정된 경우) GID 모두 root(0/root)가 아닌지 엄격히 검증합니다."""
    raw = "" if user_spec is None else str(user_spec).strip()
    assert raw, f"{context}: 비루트 user 명시 누락"

    uid_part, sep, gid_part = raw.partition(":")
    assert not _is_root_identifier(uid_part), f"{context}: root UID 실행 금지 ({raw})"
    if sep == ":":
        assert gid_part.strip(), f"{context}: 비어 있는 GID 지정 금지 ({raw})"
        assert not _is_root_identifier(gid_part), f"{context}: root GID(0/root) 실행 금지 ({raw})"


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


def _dockerfile_env_map(dockerfile_path: Path) -> dict[str, str]:
    """Dockerfile 최종 스테이지의 ENV KEY=VAL 선언을 파싱합니다."""
    logical_lines: list[str] = []
    buf = ""
    for raw_line in dockerfile_path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.endswith("\\"):
            buf += stripped[:-1].strip() + " "
        else:
            logical_lines.append((buf + stripped).strip())
            buf = ""
    if buf:
        logical_lines.append(buf.strip())

    env_vars: dict[str, str] = {}
    for line in logical_lines:
        upper = line.upper()
        if upper.startswith("FROM "):
            env_vars.clear()
        elif upper.startswith("ENV "):
            rest = line[4:].strip()
            for token in rest.split():
                if "=" in token:
                    k, _, v = token.partition("=")
                    env_vars[k.strip()] = v.strip().strip("\"'")
    return env_vars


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
            _assert_non_root_user(svc.get("user"), name)

    @pytest.mark.parametrize(
        "bad_user",
        ["", "root", "0", "0:0", "root:root", "0:10001", "10001:0", "10001:root", "00:10001", "10001:"],
    )
    def test_non_root_validator_rejects_root_uid_or_gid_variants(self, bad_user: str):
        with pytest.raises(AssertionError):
            _assert_non_root_user(bad_user, "validator-check")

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

        worker_svc = services["voice-worker"]
        worker_volumes = [str(v) for v in worker_svc.get("volumes", [])]
        assert not any(
            "/root/.cache" in v for v in worker_volumes
        ), "voice-worker 캐시가 /root/.cache에 마운트되면 안 됩니다"
        assert "whisperx_cache:/home/appuser/.cache" in worker_volumes

        worker_env = _normalize_env_map(worker_svc.get("environment"))
        for key, expected_val in EXPECTED_WORKER_CACHE_ENV.items():
            actual_val = worker_env.get(key)
            assert actual_val == expected_val, f"voice-worker env {key} 불일치: {actual_val!r} != {expected_val!r}"
            assert not actual_val.startswith("/root"), f"voice-worker env {key}가 /root를 참조하면 안 됩니다"


class TestDockerfileAndIgnoreHardening:
    """Dockerfile 비루트 USER·캐시 ENV 및 .dockerignore 민감 파일 제외 검증."""

    def test_dockerfiles_run_as_non_root(self):
        for rel in ("backend/Dockerfile", "worker/Dockerfile", "frontend/Dockerfile"):
            dockerfile = REPO_ROOT / rel
            assert dockerfile.is_file(), f"{rel} 파일이 존재해야 합니다"
            user = _final_stage_user(dockerfile)
            _assert_non_root_user(user, rel)

    def test_worker_dockerfile_sets_non_root_cache_env(self):
        env_vars = _dockerfile_env_map(REPO_ROOT / "worker/Dockerfile")
        for key, expected_val in EXPECTED_WORKER_CACHE_ENV.items():
            assert env_vars.get(key) == expected_val, f"worker/Dockerfile ENV {key} 불일치: {env_vars.get(key)!r}"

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
