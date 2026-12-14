# 运行与开发

## 配置模型

复制 `.env.example` 到 `.env`（已有配置不要覆盖），将数据库占位密码换成随机密码，再填写：

```dotenv
GENERATION_BASE_URL=https://api.deepseek.com/v1
GENERATION_MODEL=deepseek-v4-flash
GENERATION_API_KEY=你的DeepSeek密钥
GENERATION_TOKEN_FIELD=max_tokens
GENERATION_THINKING=disabled
EMBEDDING_BASE_URL=阿里云控制台中的业务空间兼容接口地址
EMBEDDING_MODEL=qwen3.7-text-embedding
EMBEDDING_API_KEY=对应地域的百炼密钥
EMBEDDING_DIMENSIONS=1024
EMBEDDING_SEND_DIMENSIONS=true
```

不要将密钥放入 `VITE_*` 变量或提交到版本库。接口地域、业务空间和计费说明见 [模型配置](providers.md)。`POSTGRES_PASSWORD` 与本地开发用 `DATABASE_URL` 中的密码应一致；Compose 会将数据库主机改为 `db`。密码出现在连接 URL 中，建议使用随机十六进制字符，或正确进行 URL 编码。

修改模型服务配置后重启后端。更换 embedding 服务、模型或维度需要导入新索引；旧索引在不兼容配置下不会用于问答。更换生成模型不需要重新计算文档向量。

## 容器启动

日常使用 `./scripts/start` 启动，`./scripts/stop` 关闭。启动会构建镜像并后台运行服务；关闭使用启动时记录的网络配置，包含可能运行的导入服务，保留数据卷。切换 `VULKAN_RAG_NETWORK=host|isolated` 前先关闭。脚本不自动导入资料。

需要 Podman、uv，以及可用的 rootless 容器网络。仓库提供固定版本的 Compose 包装命令，通过 uv 的项目缓存运行 `podman-compose`，不要求全局安装：

```sh
./scripts/compose up --build -d
./scripts/compose ps
```

入口为 `http://127.0.0.1:8080`；`APP_PORT` 可修改入口端口。前端和 API 同源，数据库仅在容器网络内可访问。后端启动时执行 Alembic 迁移。

已有 Compose 提供程序时也可以使用 `podman compose up --build -d`。构建需要从镜像及依赖仓库下载内容。受网络环境限制时可用 `./scripts/compose --podman-build-args='--network host' build`，该选项只控制镜像构建网络。

若主机缺少 `/dev/net/tun`，可以明确选择备用的 host 网络配置。本次联调正在使用该模式，入口仍为 `http://127.0.0.1:8080`；数据库绑定 `127.0.0.1:55434`，后端绑定 `127.0.0.1:18002`。它不具备标准 Compose 的网络隔离，所有后续操作都应带同一个 `-f`：

```sh
./scripts/compose -f deploy/compose.host.yaml up --build -d
./scripts/compose -f deploy/compose.host.yaml --profile tools run --rm import
./scripts/compose -f deploy/compose.host.yaml --profile tools run --rm import --execute
```

两种配置使用相同的项目名及数据卷，切换前先停止原服务，避免两个数据库进程同时访问同一卷。备用配置固定使用上述端口，不读取 `APP_PORT`。

```sh
./scripts/compose logs --tail 50 backend
./scripts/compose restart backend
./scripts/compose down
```

`down` 保留数据库卷。不要添加 `--volumes`，除非你确实希望删除全部历史、索引和缓存。数据库密码在数据库卷首次初始化时生效；修改 `.env` 不会自动修改已有数据库用户密码。

## 生成官方资料

资料构建不调用模型 API。脚本从 `ref/Vulkan-Docs/.gitlab-ci.yml` 读取官方构建镜像摘要，使用只读源码挂载，在 `data/prepared` 生成独立构建产物与哈希清单。

```sh
# 明确的项目环境：Vulkan 1.4 核心规范
python3 scripts/build_documents.py --version 1.4

# 已发布扩展的参考变体，默认无目标环境时使用；排除 provisional 扩展
python3 scripts/build_documents.py --version 1.4 --all-extensions

```

当前快照已成功构建 Vulkan 1.4 核心和 1.4 已发布扩展参考变体。尝试构建 1.2 核心时，上游构建器因条件内容中的未定义交叉引用失败，因此当前没有可用的 1.2 变体。脚本支持 `--version 1.2 --extensions VK_KHR_synchronization2` 等精确组合，但需先解决对应官方源码构建错误并成功构建，不能视为已验证支持。

每次构建也生成英文 Guide。已有完整产物不会被失败构建覆盖，默认选择最高版本，并优先选择该版本的已发布扩展参考变体，其次选择扩展最少的变体。设置了目标版本和扩展的会话只匹配明确构建的变体；包含所有扩展的参考变体不会被当成你的项目已经启用了所有扩展。

当前未生成每一种可能的版本/扩展组合。没有匹配变体时，系统要求补充导入，而不静默套用另一版本的规则。每次添加变体后，需要重新执行导入以启用它。官方构建链可能按依赖关系补充扩展，证据会同时记录请求的扩展集合与解析后的集合。

更新 `ref` 的提交后，请指定新的输出目录，例如 `--output data/prepared-next`，检查后再调整导入挂载；脚本拒绝把不同源码提交混入同一清单。导入时会核对源码提交和生成文件哈希。

## 检查与导入

```sh
# 仅解析并统计文本量，不发模型请求
./scripts/compose --profile tools run --rm import

# 显式开始向量化；首次先限制一批，验证供应商接口和返回维度
./scripts/compose --profile tools run --rm import --execute --max-batches 1

# 接着执行完整导入；复用已完成批次与缓存
./scripts/compose --profile tools run --rm import --execute
```

导入默认每批 12 条；`--batch-size` 必须遵守供应商上限（已选阿里云模型文档上限为 20）。`--max-batches` 限制新 embedding 请求批数，不限制从缓存恢复的条数。中断后运行相同命令即可续跑。只有完整索引才会切换为活动索引。

证据面板使用官方渲染文档中的富文本结构，保留列表、表格和代码缩进；前端过滤后显示。已有纯文本索引可在 `backend/` 执行 `uv run vulkan-rag enrich ../data/prepared`，补充当前索引及匹配历史证据的展示数据，不调用模型。该命令核对来源、片段文本和位置，发现不匹配时拒绝更新；检索文本和向量保持不变。容器中可用 `./scripts/compose --profile tools run --rm --no-deps --entrypoint vulkan-rag import enrich /data/prepared --refs /data/ref`；host 模式需添加 `-f deploy/compose.host.yaml`。

`EMBEDDING_PRICE_PER_MILLION_TOKENS` 可填写当前价格，单位按你的账户币种；缺少价格时明确显示无法估价。字符除以 3 只是粗略 token 估计，实际用量与账单可能不同。导入统计是全量上限估计，不会扣除未来可命中的缓存。

## 本地开发

需要 Python 3.11–3.14、uv、Node.js（建议 24 LTS）与 pnpm 12。数据库需支持 pgvector。

```sh
cd backend
uv sync --frozen
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload --no-access-log
```

另一个终端：

```sh
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```

前端开发地址 `http://127.0.0.1:5173`，`/api` 代理到本机 8000 端口。本地后端从仓库根目录 `.env` 读取配置（命令在 `backend/` 中执行）。容器数据库默认不发布端口，开发时应准备独立测试数据库，或自行添加仅绑定本机的开发端口。

本地导入：

```sh
cd backend
uv run vulkan-rag ingest ../data/prepared
uv run vulkan-rag ingest ../data/prepared --execute --max-batches 1
```

## 自动检查与人工验收

```sh
cd backend
uv run ruff check app migrations tests
uv run pytest -q
# 指定可创建临时数据库的测试服务，运行真实 PostgreSQL/pgvector 集成测试
TEST_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@127.0.0.1:PORT/postgres uv run pytest -q
```

集成测试创建随机命名的临时数据库，结束后删除该测试数据库。未设置 `TEST_DATABASE_URL` 时会明确跳过集成测试。

```sh
cd frontend
pnpm build
pnpm exec playwright install chromium
pnpm test:e2e
```

浏览器测试中的模型回答采用受控数据，不代表真实模型质量。实际题集执行：

```sh
# 只显示选中的题量
python3 scripts/evaluate.py
# 显式运行单题，随后再运行全量；会调用已配置的付费服务
python3 scripts/evaluate.py --execute --ids 01
python3 scripts/evaluate.py --execute
```

输入固定在 `eval/questions.json`。结果默认写入 `data/evaluation.json`，保留相应验收会话；需要人工填写每题的 `human_pass` 与 `human_notes`，不能将自动引用校验当成语义验收。验收规则见 [acceptance.md](acceptance.md)。

## 已知运行约束

- 后端运行单个 worker，避免多个进程在启动时互相标记正在回答的消息。进程重启会把未完成回答标记为中断。
- 向量检索当前使用精确扫描，适合个人资料规模；尚未声称具备大规模近似向量索引的性能。
- 不调用外部图片解析服务；图片只保留说明与“内容未解析”标记。
- 无引用的模型回答会保守标记为引用校验失败，包括可能合理的纯追问；不会把无引用答案标为正常完成。
- 取消请求尽力停止后续工作，不能撤销已经产生的供应商费用。
- 当前执行环境缺少 `/dev/net/tun`。默认 Podman 网络在此环境不能工作，已用临时 host 网络配置进行容器验证；正式 Compose 保留隔离网络。普通主机需先确认 rootless Podman 网络可用。
