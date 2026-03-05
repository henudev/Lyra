from __future__ import annotations

import json
import mimetypes
import os
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .docker_runtime import DockerError, DockerRuntime
from .service import InstanceService, Paths
from .store import JsonStore

BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"
DEFAULTS_DIR = BASE_DIR / "defaults"
RUNTIME_DIR = BASE_DIR / "runtime"
DATA_DIR = BASE_DIR / "data"
STORE_FILE = DATA_DIR / "instances.json"

HOST = os.environ.get("LYRA_HOST", "0.0.0.0")
PORT = int(os.environ.get("LYRA_PORT", "8080"))
DEFAULT_IMAGE = os.environ.get("OPENCLAW_IMAGE", "alpine/openclaw:main")
START_PORT = int(os.environ.get("OPENCLAW_HOST_PORT_START", "28000"))
END_PORT = int(os.environ.get("OPENCLAW_HOST_PORT_END", "28999"))

service = InstanceService(
    paths=Paths(BASE_DIR, DEFAULTS_DIR, RUNTIME_DIR, DATA_DIR),
    store=JsonStore(STORE_FILE),
    runtime=DockerRuntime(),
    default_image=DEFAULT_IMAGE,
    start_port=START_PORT,
    end_port=END_PORT,
)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/api/health":
            self._json(HTTPStatus.OK, service.health())
            return
        if path == "/api/config-versions":
            self._json(HTTPStatus.OK, {"versions": service.list_config_versions()})
            return
        if path == "/api/default-configs":
            self._json(HTTPStatus.OK, {"items": service.list_default_config_history()})
            return
        m = re.match(r"^/api/default-configs/([^/]+)$", path)
        if m:
            version = m.group(1)
            file_path = query.get("file", [None])[0]
            self._json(HTTPStatus.OK, service.get_default_config(version, file_path))
            return
        if path == "/api/instances":
            self._json(HTTPStatus.OK, {"instances": service.list_instances()})
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            if path == "/api/instances":
                body = self._read_json()
                inst = service.create_instance(
                    user_id=str(body.get("userId", "")).strip(),
                    config_version=(str(body["configVersion"]).strip() if body.get("configVersion") else None),
                    image=(str(body["image"]).strip() if body.get("image") else None),
                )
                self._json(HTTPStatus.CREATED, inst)
                return
            if path == "/api/default-configs":
                body = self._read_json()
                result = service.save_default_config_version(
                    base_version=(
                        str(body.get("baseVersion", "")).strip() if body.get("baseVersion") else None
                    ),
                    target_version=str(body.get("targetVersion", "")).strip(),
                    updates=body.get("updates", []),
                    note=(str(body.get("note", "")).strip() if body.get("note") else ""),
                )
                self._json(HTTPStatus.CREATED, result)
                return

            for action in ("start", "stop", "restart", "reset-config"):
                m = re.match(rf"^/api/instances/([^/]+)/{action}$", path)
                if m:
                    instance_id = m.group(1)
                    if action == "start":
                        inst = service.start_instance(instance_id)
                    elif action == "stop":
                        inst = service.stop_instance(instance_id)
                    elif action == "restart":
                        inst = service.restart_instance(instance_id)
                    else:
                        body = self._read_json(optional=True)
                        version = body.get("configVersion") if body else None
                        inst = service.reset_config(instance_id, version)
                    self._json(HTTPStatus.OK, inst)
                    return

            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
        except (ValueError, RuntimeError, DockerError) as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:  # pragma: no cover
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        m = re.match(r"^/api/instances/([^/]+)$", path)
        if not m:
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        try:
            service.delete_instance(m.group(1))
            self._json(HTTPStatus.NO_CONTENT, {})
        except (ValueError, DockerError) as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:  # pragma: no cover
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def log_message(self, fmt: str, *args: object) -> None:
        return

    def _read_json(self, optional: bool = False) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length == 0:
            if optional:
                return {}
            raise ValueError("Request body is required")

        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError("Invalid JSON body") from exc

    def _json(self, status: HTTPStatus, payload: dict) -> None:
        self.send_response(status.value)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if status == HTTPStatus.NO_CONTENT:
            self.send_header("Content-Length", "0")
        else:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if status != HTTPStatus.NO_CONTENT:
            self.wfile.write(body)

    def _serve_static(self, path: str) -> None:
        if path in ("", "/"):
            target = WEB_DIR / "index.html"
        elif path.startswith("/static/"):
            relative = path[len("/static/") :]
            target = WEB_DIR / relative
        else:
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        try:
            target = target.resolve(strict=False)
            web_root = WEB_DIR.resolve(strict=True)
        except FileNotFoundError:
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        if web_root not in target.parents and target != web_root:
            self._json(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
            return

        if not target.exists() or not target.is_file():
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        content = target.read_bytes()
        self.send_response(HTTPStatus.OK.value)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Lyra OpenClaw Manager listening on http://{HOST}:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
