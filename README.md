# Lyra OpenClaw Manager (v0.1)

面向 OpenClaw 多用户容器实例管理的最小实现：
- 每个用户一个容器实例（`openclaw-<user_id>`）
- 首次创建时自动继承统一默认配置（`defaults/v1`）
- 前端管理页支持创建、启停、重启、重置配置、删除
- 默认配置支持在线管理（查看、编辑、保存为新版本、历史版本回溯）

## 项目结构

```text
app/                      # 控制平面后端 API
web/                      # 前端管理页面
defaults/v1/              # 默认配置模板（可版本化扩展）
runtime/users/            # 每个用户的 .openclaw 数据目录
runtime/backups/          # 配置重置前的备份
scripts/test_openclaw_docker.sh
docker-compose.yml
```

## 快速启动（本机）

```bash
cd /Users/shu/github/Lyra
python3 -m app.server
```

打开：`http://127.0.0.1:8080`

## 通过 Docker Compose 启动控制平面

```bash
docker compose up -d --build
```

说明：
- 控制平面通过挂载 `/var/run/docker.sock` 管理宿主机 Docker 容器
- 用户实例将使用 `OPENCLAW_IMAGE`（默认 `alpine/openclaw:main`）

## 关键 API

- `GET /api/health`
- `GET /api/config-versions`
- `GET /api/default-configs`（历史版本）
- `GET /api/default-configs/{version}?file=<path>`（查看版本内文件内容）
- `POST /api/default-configs`（基于某版本保存新版本；`targetVersion` 必须为 `x.y.z`）
- `GET /api/instances`
- `POST /api/instances`
- `POST /api/instances/{id}/start|stop|restart|reset-config`
- `DELETE /api/instances/{id}`

## 默认配置继承机制

- 默认配置目录：`defaults/<version>/`
- 创建实例时：若用户目录中不存在 `.initialized`，复制该版本默认配置
- 用户目录：`runtime/users/<user_id>/.openclaw`
- 重置配置：先备份到 `runtime/backups/`，再重新注入默认配置
- 在线保存默认配置时不会覆盖旧版本，必须输入目标版本号（如 `1.0.0`），便于部署时按版本选择

## 与 OpenClaw 官方 Docker 说明对齐

实现参考以下官方文档：
- 安装文档（Docker）：[docs.openclaw.ai/install/docker](https://docs.openclaw.ai/install/docker)
- 镜像页面：[hub.docker.com/r/alpine/openclaw](https://hub.docker.com/r/alpine/openclaw)

当前实现基于官方镜像 `alpine/openclaw:main` 启动用户实例；如需生产化，请按官方 onboarding 与认证流程补齐真实用户级配置（token、provider、模型等）。

## 测试脚本

```bash
./scripts/test_openclaw_docker.sh
```

测试步骤：
1. 校验 Docker 可用
2. 拉取 `alpine/openclaw:main`
3. 运行镜像 smoke test
4. 启动控制平面并调用实例管理 API
5. 轮询用户实例端点连通性（20s 窗口）

> 若环境中缺少 Docker daemon 或 OpenClaw 运行时凭据，实例创建可能失败，脚本会输出失败响应用于排查。
