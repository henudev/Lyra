from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .docker_runtime import DockerError, DockerRuntime
from .store import JsonStore


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Paths:
    base_dir: Path
    defaults_dir: Path
    runtime_dir: Path
    data_dir: Path


class InstanceService:
    USER_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{3,64}$")
    LEGACY_VERSION_PATTERN = re.compile(r"^v(\d+)$")
    SEMVER_PATTERN = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
    MAX_EDIT_FILE_SIZE = 512 * 1024

    def __init__(
        self,
        paths: Paths,
        store: JsonStore,
        runtime: DockerRuntime,
        default_image: str = "alpine/openclaw:main",
        start_port: int = 28000,
        end_port: int = 28999,
    ) -> None:
        self.paths = paths
        self.store = store
        self.runtime = runtime
        self.default_image = default_image
        self.start_port = start_port
        self.end_port = end_port
        self.users_root = self.paths.runtime_dir / "users"
        self.backups_root = self.paths.runtime_dir / "backups"
        self.users_root.mkdir(parents=True, exist_ok=True)
        self.backups_root.mkdir(parents=True, exist_ok=True)

    def health(self) -> dict[str, Any]:
        ok, detail = self.runtime.check()
        return {
            "ok": ok,
            "docker": detail,
            "default_image": self.default_image,
            "default_config_version": self.resolve_default_version(),
        }

    def resolve_default_version(self) -> str:
        versions = self.list_config_versions()
        if not versions:
            raise ValueError("No default config version found under defaults/")
        return versions[-1]

    def list_config_versions(self) -> list[str]:
        if not self.paths.defaults_dir.exists():
            return []
        versions = [p.name for p in self.paths.defaults_dir.iterdir() if p.is_dir()]
        return sorted(versions, key=self._version_sort_key)

    def list_default_config_history(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        versions = self.list_config_versions()
        if not versions:
            return items

        latest = versions[-1]
        for version in versions:
            version_dir = self.paths.defaults_dir / version
            meta = self._read_version_meta(version_dir)
            files = self._list_editable_files(version_dir)
            items.append(
                {
                    "version": version,
                    "created_at": meta.get("created_at", ""),
                    "base_version": meta.get("base_version", ""),
                    "note": meta.get("note", ""),
                    "file_count": len(files),
                    "is_latest": version == latest,
                }
            )
        return items

    def get_default_config(self, version: str, file_path: str | None = None) -> dict[str, Any]:
        version_dir = self._resolve_version_dir(version)
        files = self._list_editable_files(version_dir)
        if not files:
            raise ValueError(f"No editable config files found for version={version}")

        selected = file_path or files[0]
        selected = self._normalize_relative_file_path(selected)
        if selected not in files:
            raise ValueError(f"Unknown file path in version {version}: {selected}")

        abs_file = version_dir / selected
        content = abs_file.read_text(encoding="utf-8")
        meta = self._read_version_meta(version_dir)
        return {
            "version": version,
            "metadata": {
                "created_at": meta.get("created_at", ""),
                "base_version": meta.get("base_version", ""),
                "note": meta.get("note", ""),
            },
            "files": files,
            "selected_file": selected,
            "content": content,
        }

    def save_default_config_version(
        self,
        *,
        base_version: str | None,
        target_version: str,
        updates: list[dict[str, str]],
        note: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(updates, list):
            raise ValueError("updates must be a list")
        if not updates:
            raise ValueError("updates cannot be empty")
        if not self.SEMVER_PATTERN.fullmatch((target_version or "").strip()):
            raise ValueError("targetVersion must match x.y.z (e.g. 1.0.0)")

        base = base_version or self.resolve_default_version()
        base_dir = self._resolve_version_dir(base)
        new_version = target_version.strip()
        new_dir = self.paths.defaults_dir / new_version
        if new_dir.exists():
            raise RuntimeError(f"Version directory already exists: {new_dir}")

        shutil.copytree(base_dir, new_dir)

        for item in updates:
            if not isinstance(item, dict):
                raise ValueError("each update must be an object with path/content")
            rel = self._normalize_relative_file_path(item.get("path", ""))
            if not rel:
                raise ValueError("update path cannot be empty")
            content = item.get("content")
            if content is None:
                raise ValueError(f"missing content for path={rel}")
            target = self._safe_join(new_dir, rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

        self._write_version_meta(
            new_dir,
            {
                "created_at": utc_now(),
                "base_version": base,
                "note": (note or "").strip(),
            },
        )

        files = self._list_editable_files(new_dir)
        return {
            "version": new_version,
            "base_version": base,
            "created_at": self._read_version_meta(new_dir).get("created_at", ""),
            "note": (note or "").strip(),
            "files": files,
        }

    def list_instances(self) -> list[dict[str, Any]]:
        db = self.store.read()
        instances = db.get("instances", [])
        for inst in instances:
            status = self.runtime.container_status(inst["container_name"])
            inst["runtime_status"] = status
            inspect_data = self.runtime.inspect(inst["container_name"])
            if inspect_data:
                inst["container_id"] = inspect_data.get("Id", "")[:12]
                inst["started_at"] = (
                    inspect_data.get("State", {}).get("StartedAt") or inst.get("started_at")
                )
        self.store.write(db)
        return instances

    def create_instance(
        self,
        *,
        user_id: str,
        config_version: str | None = None,
        image: str | None = None,
    ) -> dict[str, Any]:
        self._validate_user_id(user_id)
        version = config_version or self.resolve_default_version()
        if version not in self.list_config_versions():
            raise ValueError(f"Unknown config version: {version}")

        db = self.store.read()
        existing = self._find_by_user(db, user_id)
        if existing:
            raise ValueError(f"Instance already exists for user_id={user_id}")

        host_port = self._allocate_port(db)
        container_name = f"openclaw-{user_id}"
        if self.runtime.container_exists(container_name):
            raise ValueError(
                f"Docker container {container_name} already exists. Remove it first or use another user id."
            )

        instance_id = str(uuid4())
        user_home = self.users_root / user_id / ".openclaw"
        self._ensure_initialized(user_home, version)

        new_inst: dict[str, Any] = {
            "id": instance_id,
            "user_id": user_id,
            "container_name": container_name,
            "runtime_status": "creating",
            "host_port": host_port,
            "image": image or self.default_image,
            "config_version": version,
            "user_home_dir": str(user_home),
            "container_id": "",
            "created_at": utc_now(),
            "updated_at": utc_now(),
            "last_error": "",
        }
        db["instances"].append(new_inst)
        self.store.write(db)

        try:
            cid = self.runtime.create_openclaw_container(
                name=container_name,
                image=new_inst["image"],
                host_port=host_port,
                user_home_dir=user_home,
                extra_env={"OPENCLAW_BASE_CONFIG_VERSION": version},
            )
            new_inst["container_id"] = cid[:12]
            new_inst["runtime_status"] = self.runtime.container_status(container_name)
            new_inst["updated_at"] = utc_now()
        except DockerError as exc:
            new_inst["runtime_status"] = "error"
            new_inst["last_error"] = str(exc)
            new_inst["updated_at"] = utc_now()
            self.store.write(db)
            raise

        self.store.write(db)
        return new_inst

    def start_instance(self, instance_id: str) -> dict[str, Any]:
        inst = self._find_instance_or_raise(instance_id)
        self.runtime.start(inst["container_name"])
        return self._refresh_and_save(inst)

    def stop_instance(self, instance_id: str) -> dict[str, Any]:
        inst = self._find_instance_or_raise(instance_id)
        self.runtime.stop(inst["container_name"])
        return self._refresh_and_save(inst)

    def restart_instance(self, instance_id: str) -> dict[str, Any]:
        inst = self._find_instance_or_raise(instance_id)
        self.runtime.stop(inst["container_name"])
        self.runtime.start(inst["container_name"])
        return self._refresh_and_save(inst)

    def delete_instance(self, instance_id: str) -> None:
        db = self.store.read()
        idx = next((i for i, ins in enumerate(db.get("instances", [])) if ins["id"] == instance_id), -1)
        if idx < 0:
            raise ValueError("Instance not found")
        inst = db["instances"][idx]

        if self.runtime.container_exists(inst["container_name"]):
            self.runtime.remove(inst["container_name"])

        db["instances"].pop(idx)
        self.store.write(db)

    def reset_config(self, instance_id: str, config_version: str | None = None) -> dict[str, Any]:
        inst = self._find_instance_or_raise(instance_id)
        version = config_version or self.resolve_default_version()
        if version not in self.list_config_versions():
            raise ValueError(f"Unknown config version: {version}")

        user_home = Path(inst["user_home_dir"])
        backup_dir = self.backups_root / inst["user_id"] / datetime.now().strftime("%Y%m%d%H%M%S")
        backup_dir.parent.mkdir(parents=True, exist_ok=True)

        if user_home.exists():
            shutil.copytree(user_home, backup_dir, dirs_exist_ok=True)

        if self.runtime.container_status(inst["container_name"]) == "running":
            self.runtime.stop(inst["container_name"])

        if user_home.exists():
            shutil.rmtree(user_home)

        self._ensure_initialized(user_home, version)
        self.runtime.start(inst["container_name"])

        inst["config_version"] = version
        inst["updated_at"] = utc_now()
        return self._refresh_and_save(inst)

    def _refresh_and_save(self, inst: dict[str, Any]) -> dict[str, Any]:
        db = self.store.read()
        target = next((x for x in db.get("instances", []) if x["id"] == inst["id"]), None)
        if target is None:
            raise ValueError("Instance not found")
        target["runtime_status"] = self.runtime.container_status(target["container_name"])
        inspect_data = self.runtime.inspect(target["container_name"])
        if inspect_data:
            target["container_id"] = inspect_data.get("Id", "")[:12]
        target["updated_at"] = utc_now()
        self.store.write(db)
        return target

    def _find_instance_or_raise(self, instance_id: str) -> dict[str, Any]:
        db = self.store.read()
        inst = next((ins for ins in db.get("instances", []) if ins["id"] == instance_id), None)
        if not inst:
            raise ValueError("Instance not found")
        return inst

    def _find_by_user(self, db: dict[str, Any], user_id: str) -> dict[str, Any] | None:
        for ins in db.get("instances", []):
            if ins["user_id"] == user_id:
                return ins
        return None

    def _validate_user_id(self, user_id: str) -> None:
        if not self.USER_ID_PATTERN.fullmatch(user_id):
            raise ValueError("user_id must match ^[a-zA-Z0-9_-]{3,64}$")

    def _allocate_port(self, db: dict[str, Any]) -> int:
        used_ports = {int(ins["host_port"]) for ins in db.get("instances", [])}
        for p in range(self.start_port, self.end_port + 1):
            if p not in used_ports:
                return p
        raise RuntimeError("No available host port in configured range")

    def _ensure_initialized(self, user_home: Path, config_version: str) -> None:
        default_dir = self.paths.defaults_dir / config_version
        if not default_dir.exists():
            raise ValueError(f"Missing default config version directory: {default_dir}")

        user_home.mkdir(parents=True, exist_ok=True)
        marker = user_home / ".initialized"
        if marker.exists():
            return

        shutil.copytree(default_dir, user_home, dirs_exist_ok=True)
        workspace = user_home / "workspace"
        workspace.mkdir(parents=True, exist_ok=True)
        marker.write_text(utc_now(), encoding="utf-8")
        (user_home / ".base_version").write_text(config_version, encoding="utf-8")

    def _version_sort_key(self, version: str) -> tuple[Any, ...]:
        semver = self.SEMVER_PATTERN.fullmatch(version)
        if semver:
            return (2, int(semver.group(1)), int(semver.group(2)), int(semver.group(3)))
        legacy = self.LEGACY_VERSION_PATTERN.fullmatch(version)
        if legacy:
            return (1, int(legacy.group(1)), 0, 0)
        return (0, version, 0, 0)

    def _resolve_version_dir(self, version: str) -> Path:
        if version not in self.list_config_versions():
            raise ValueError(f"Unknown config version: {version}")
        version_dir = self.paths.defaults_dir / version
        if not version_dir.exists() or not version_dir.is_dir():
            raise ValueError(f"Invalid version directory: {version}")
        return version_dir

    def _read_version_meta(self, version_dir: Path) -> dict[str, Any]:
        meta_file = version_dir / ".meta.json"
        if not meta_file.exists():
            return {}
        try:
            return json.loads(meta_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}

    def _write_version_meta(self, version_dir: Path, data: dict[str, Any]) -> None:
        meta_file = version_dir / ".meta.json"
        meta_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _list_editable_files(self, version_dir: Path) -> list[str]:
        items: list[str] = []
        for p in sorted(version_dir.rglob("*")):
            if not p.is_file():
                continue
            if p.name == ".meta.json":
                continue
            if p.name == ".gitkeep":
                continue
            rel = p.relative_to(version_dir).as_posix()
            parts = rel.split("/")
            if any(part.startswith(".") and part not in (".", "..") for part in parts):
                continue
            # Skip big files from the online editor to keep UI/API responsive.
            if p.stat().st_size > self.MAX_EDIT_FILE_SIZE:
                continue
            items.append(rel)
        return items

    def _normalize_relative_file_path(self, path: str) -> str:
        cleaned = path.strip().replace("\\", "/")
        while "//" in cleaned:
            cleaned = cleaned.replace("//", "/")
        cleaned = cleaned.lstrip("/")
        if cleaned in ("", ".", "..") or "/../" in f"/{cleaned}/" or cleaned.endswith("/.."):
            raise ValueError(f"Invalid file path: {path}")
        return cleaned

    def _safe_join(self, root: Path, rel_path: str) -> Path:
        target = (root / rel_path).resolve(strict=False)
        root_resolved = root.resolve(strict=True)
        if root_resolved not in target.parents and target != root_resolved:
            raise ValueError(f"Unsafe path: {rel_path}")
        return target
