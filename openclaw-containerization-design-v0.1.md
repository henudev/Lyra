# OpenClaw 容器化部署系统分析与开发方案（v0.1）

## 1. 文档信息
- 版本：`v0.1`
- 日期：`2026-03-05`
- 状态：初版设计（可用于 MVP 实施）
- 目标：实现「每用户一个 OpenClaw 容器实例」，并在实例初始化时统一继承默认配置。

## 2. 背景与目标
你希望将 OpenClaw 容器化，并支持多用户使用。核心诉求是：
1. 不同用户分配不同 OpenClaw 实例（强隔离，1 用户 = 1 容器）。
2. 每个容器初始化时都基于同一份默认配置启动，保证一致性。

本方案在满足核心诉求的基础上，补充可运维、可扩展、可审计的工程能力，支持从 MVP 到生产的平滑演进。

## 3. 范围与边界
### 3.1 本期范围（v0.1）
- OpenClaw 容器镜像构建与版本管理。
- 实例生命周期管理（创建、启动、停止、重建、删除）。
- 默认配置模板管理（版本化）。
- 用户实例初始化时自动拷贝默认配置。
- 基础监控、日志、审计能力。
- 通过 API/后台管理服务分配实例。

### 3.2 非本期重点
- 复杂计费系统（可留接口）。
- 跨地域多活。
- 高级弹性调度（如全自动成本优化）。

## 4. 需求分析
### 4.1 功能需求
- 用户实例隔离：每个用户对应独立容器、独立配置目录、独立数据卷。
- 默认配置继承：实例首次创建时自动加载统一默认配置。
- 个性化配置：用户可在默认配置基础上覆盖局部项，不影响其他用户。
- 生命周期管理：支持创建、查询状态、停止、重启、销毁、重建。
- 可追踪性：记录谁在何时创建/修改了实例与配置。

### 4.2 非功能需求
- 安全：容器最小权限运行，用户间网络和存储隔离。
- 可靠：容器异常可自动拉起；配置初始化幂等。
- 可扩展：支持 10 -> 1000 用户规模线性扩展。
- 可观测：指标、日志、告警闭环。
- 可维护：默认配置支持版本化与灰度升级。

## 5. 总体架构设计
采用「控制平面 + 实例平面」架构。

### 5.1 控制平面（Control Plane）
- `API Gateway / Admin API`：接收管理请求（创建/销毁实例等）。
- `Instance Orchestrator`：调用编排层（Docker/K8s）完成容器生命周期操作。
- `Config Template Service`：管理默认配置版本，提供只读模板。
- `Metadata DB`：记录用户、实例、配置版本、操作审计。
- `Auth Service`：统一认证鉴权（建议 OIDC/JWT）。

### 5.2 实例平面（Data/Runtime Plane）
- `OpenClaw Runtime Container`：每用户一个容器实例。
- `User Config Volume`：每实例独立持久化卷（配置和运行数据）。
- `Init 机制`：启动前将默认配置模板复制到用户卷（仅首次或显式重置）。

### 5.3 逻辑拓扑
1. 管理端调用 `POST /instances`。
2. Orchestrator 创建用户实例（Deployment/Container + PVC/Volume）。
3. Init 步骤检测用户配置目录是否为空。
4. 若为空，复制 `default-config@version` 到用户目录。
5. 主容器启动 OpenClaw，挂载用户目录运行。

## 6. 默认配置继承机制（核心）
### 6.1 设计原则
- 统一来源：默认配置只有一个发布源（例如 Git 仓库或对象存储）。
- 版本固定：实例创建时绑定默认配置版本，确保可复现。
- 幂等初始化：目录非空时不覆盖，防止误删用户自定义配置。
- 可回滚：支持按版本重建实例。

### 6.2 推荐实现
- 默认配置存储在 `config-repo`，按目录版本管理：
  - `defaults/v1/`
  - `defaults/v2/`
- 创建实例时写入 `config_version` 元数据，例如 `v1`。
- 使用 `initContainer`（K8s）或 `entrypoint-init`（Docker）执行：
  - 若 `/data/config/.initialized` 不存在：
    - `cp -a /defaults/* /data/config/`
    - 写入 `/data/config/.initialized`
    - 写入 `/data/config/.base_version`
  - 若存在，跳过拷贝。

### 6.3 用户覆盖策略
- 默认配置文件只作为初始基线。
- 用户修改写入自己的卷内文件，不回写默认模板源。
- 平台可提供「重置为默认配置」操作，执行前强制备份。

## 7. 多用户隔离设计
### 7.1 资源隔离
- 每实例独立容器 + 独立卷（PVC/Volume）。
- 为容器设置 CPU/Memory request/limit，避免资源争抢。
- 配置 `ulimit`、进程数限制、防止单实例滥用。

### 7.2 安全隔离
- 容器以非 root 用户运行，禁用特权模式。
- 文件系统只读化（除必要写目录）。
- 网络策略限制横向访问（仅允许必要出口）。
- Secret 通过 K8s Secret/密钥管理系统注入，不进镜像。

### 7.3 访问隔离
- 用户访问入口通过鉴权网关。
- 路由映射规则：`user_id -> instance endpoint`。
- 严禁客户端直连容器 IP。

## 8. 数据模型（控制平面）
建议最小表结构如下：

### 8.1 `users`
- `id` (PK)
- `username`
- `status`
- `created_at`

### 8.2 `instances`
- `id` (PK)
- `user_id` (FK)
- `instance_name`（例如 `openclaw-u123`）
- `runtime_status`（creating/running/stopped/error）
- `image_tag`
- `config_version`
- `volume_ref`
- `created_at`
- `updated_at`

### 8.3 `config_revisions`
- `id` (PK)
- `instance_id` (FK)
- `revision_no`
- `change_source`（system/user/reset）
- `snapshot_uri`
- `created_at`

### 8.4 `audit_logs`
- `id` (PK)
- `actor`
- `action`
- `target_type`
- `target_id`
- `details_json`
- `created_at`

## 9. API 设计（MVP）
### 9.1 创建实例
- `POST /v1/instances`
- 入参：`user_id`, `image_tag`, `config_version(optional, default=current_default)`
- 出参：`instance_id`, `status`

### 9.2 查询实例
- `GET /v1/instances/{instance_id}`
- 返回状态、资源使用、配置版本、最近事件。

### 9.3 用户实例快捷查询
- `GET /v1/users/{user_id}/instance`

### 9.4 运维操作
- `POST /v1/instances/{id}/start`
- `POST /v1/instances/{id}/stop`
- `POST /v1/instances/{id}/restart`
- `POST /v1/instances/{id}/reset-config`（触发备份后重置）
- `DELETE /v1/instances/{id}`

## 10. 部署方案
## 10.1 方案 A：Docker Compose（小规模）
适用场景：单机、内网、小团队、快速验证。

组成：
- `openclaw-control-api`
- `postgres`
- `redis`（可选）
- 每用户一个 `openclaw-user-<id>` 容器（由控制服务动态拉起）

优点：上手快。  
限制：调度与弹性能力弱，运维复杂度会随用户数上升。

## 10.2 方案 B：Kubernetes（推荐生产）
适用场景：中大规模、多节点、高可用。

建议资源：
- 控制平面服务：Deployment + HPA
- 每用户实例：Deployment（1 副本）+ PVC
- 初始化配置：InitContainer
- 入口：Ingress + Auth

优点：标准化、可扩容、运维能力完整。  
限制：初始建设成本较高。

## 11. 容器镜像与启动设计
### 11.1 Dockerfile 基线
- 基础镜像尽量精简（如 `debian-slim` / `distroless`）。
- 多阶段构建，减少最终镜像体积。
- 固定依赖版本，避免漂移。
- 添加 `HEALTHCHECK`。

### 11.2 启动流程
1. Init 阶段准备配置（首次拷贝默认配置）。
2. 主进程启动 OpenClaw。
3. 健康检查通过后对外服务。

### 11.3 关键环境变量
- `OPENCLAW_USER_ID`
- `OPENCLAW_CONFIG_DIR=/data/config`
- `OPENCLAW_DATA_DIR=/data/runtime`
- `OPENCLAW_LOG_LEVEL`
- `OPENCLAW_BASE_CONFIG_VERSION`

## 12. 监控、日志、告警
### 12.1 指标
- 实例数、运行状态分布、启动成功率。
- 单实例 CPU/内存/磁盘用量。
- API 延迟、错误率。

### 12.2 日志
- 控制平面结构化日志（JSON）。
- 实例日志按 `instance_id` 聚合检索。
- 审计日志长期保留（合规可查）。

### 12.3 告警
- 实例反复重启（CrashLoop）。
- 初始化失败率超过阈值。
- 资源使用超限。
- 控制平面 API 错误率高。

## 13. 备份与恢复
- 用户卷定期快照（每日增量 + 每周全量）。
- 配置快照与版本记录联动。
- 提供按实例一键恢复流程（恢复卷 + 重启容器）。

## 14. 开发实施计划（v0.1）
### 阶段 0：设计冻结（1-2 天）
- 输出接口定义、数据模型、目录结构。
- 确认默认配置来源及发布流程。

### 阶段 1：MVP 构建（1-2 周）
- 完成控制 API：创建/查询/启停/删除。
- 完成实例初始化逻辑（默认配置拷贝 + 幂等）。
- 完成最小监控与日志采集。
- 支持 20-50 用户规模压测。

### 阶段 2：生产增强（1-2 周）
- 增加鉴权与审计。
- 增加重置配置、备份恢复能力。
- 增加告警与容量评估看板。

### 阶段 3：稳定性提升（持续）
- 优化冷启动时间。
- 完善限流、重试、熔断策略。
- 引入灰度发布与配置版本升级策略。

## 15. 测试与验收标准
### 15.1 功能验收
- 创建 100 个用户实例，均成功初始化默认配置。
- 任意用户改动配置不影响其他用户实例。
- 删除并重建实例后，能按指定默认版本重新初始化。

### 15.2 稳定性验收
- 单实例异常退出可自动恢复。
- 控制平面服务重启后，实例状态可正确回填。

### 15.3 安全验收
- 无跨用户卷访问。
- 无未经授权的实例操作接口访问。
- Secret 不落盘到镜像层。

## 16. 风险与规避
- 默认配置升级引发兼容问题：采用版本固定 + 灰度发布 + 可回滚。
- 用户规模上涨导致调度压力：提前设置资源配额并做分层扩容。
- 容器启动慢影响体验：预拉镜像、优化镜像体积、并发控制。
- 用户误操作配置：引入配置快照与快速恢复。

## 17. 目录与命名建议
### 17.1 仓库结构建议
```text
openclaw-platform/
  control-plane/
  runtime-image/
  deploy/
    k8s/
    compose/
  config-defaults/
    v1/
    v2/
  docs/
```

### 17.2 文档版本命名建议
- 当前文档：`openclaw-containerization-design-v0.1.md`
- 后续版本：`openclaw-containerization-design-v0.2.md`、`...-v1.0.md`

## 18. v0.1 结论
该方案满足你的核心要求：
1. 每个用户独立容器实例，强隔离。
2. 实例创建时统一继承默认配置，并保证初始化幂等。

建议先以 MVP 跑通「创建实例 -> 默认配置注入 -> 用户独立运行 -> 可观测运维」主链路，再进入生产增强阶段。
