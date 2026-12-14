# Vulkan RAG

面向个人 Vulkan 开发的问答工具：根据本地官方资料检索证据，通过外部模型 API 回答问题，并提供可核对的引用。

## 已确认方案

- 前端：Vue 3、Vite、TypeScript、Naive UI。
- 后端：uv、FastAPI、PostgreSQL、pgvector。
- 部署：Podman Compose，前端、后端、数据库三个服务，仅本机访问。
- 能力：中文多轮问答、代码及 validation 报错解释、流式回答、证据展开、历史会话。
- 定位：辅助使用者理解和开发 Vulkan，由使用者决定如何修改项目。

## 文档

- [产品与技术设计](docs/design.md)
- [分阶段实施计划](docs/implementation-plan.md)
- [验收题集与检查方法](docs/acceptance.md)
- [运行、导入与开发](docs/running.md)
- [DeepSeek 与阿里云配置](docs/providers.md)
- [实际验证记录](docs/verification.md)

## 当前状态

已实现前后端、混合检索、固定证据引用、文档构建与可恢复导入、Podman Compose 配置。本仓库的 `ref/` 保存 Vulkan-Docs 和 Vulkan-Guide 参考源码。

启动：`./scripts/start`；关闭：`./scripts/stop`。脚本可从任意目录运行，关闭保留全部数据库数据。启动自动选择网络模式，缺少 `/dev/net/tun` 时使用仅本机监听的 host 配置；也可用 `VULKAN_RAG_NETWORK=host` 或 `isolated` 明确指定。启动会构建最新镜像，但不会自动执行付费资料入库。

生成模型与 embedding 分别配置；当前使用用户配置的 DeepSeek `deepseek-flash` 和阿里云 `qwen3.7-text-embedding`（1024 维）。9,466 个资料片段已完成真实向量化并启用。后端 20 项测试、前端生产构建及 2 项浏览器测试已通过，真实 30 题已执行；人工质量验收尚未通过，发现的问题见验证记录。

```sh
# 填好 .env 后启动（首次参考 .env.example）
./scripts/compose up --build -d
# 构建资料；不调用模型
python3 scripts/build_documents.py --version 1.4 --all-extensions
# 预览导入量，再明确启动付费向量化
./scripts/compose --profile tools run --rm import
./scripts/compose --profile tools run --rm import --execute
```

打开 `http://127.0.0.1:8080`。详细前置条件、目标环境变体与运行限制见运行文档。
