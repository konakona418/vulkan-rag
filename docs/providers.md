# 已选模型与配置

用户选择：生成使用 DeepSeek `deepseek-v4-flash`，向量使用阿里云 `qwen3.7-text-embedding`。密钥分别配置，只在后端使用。

核查日期：2026-12-14。以下事实来自实际读取的官方页面，真实账户权限、配额和计费以对应控制台为准。

## 阿里云 embedding

- 模型：`qwen3.7-text-embedding`。
- 文本向量默认维度 1024，支持 256、512、768、1024、1536、2048、2560。项目示例显式请求 1024 维，并校验返回维度。
- 文档列出的批次大小为 20；导入默认 12。若调整批次大小，应遵守供应商限制。
- 北京地域 OpenAI 兼容地址示例：`https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`。
- 新加坡地址示例：`https://{WorkspaceId}.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1`。
- `WorkspaceId` 必须替换为实际业务空间 ID，地域需与密钥及已开通模型一致。项目不猜测账户空间，也不自动使用其他模型。

官方来源：[Embedding 文档](https://help.aliyun.com/zh/model-studio/embedding)。

该页面列出的北京同步接口单价为每千输入 token 0.0005 元，即每百万 0.5 元；新加坡为每千 0.000525 元，即每百万 0.525 元。示例保留价格为空，使用者应根据当前地域、接口和账户账单填入 `EMBEDDING_PRICE_PER_MILLION_TOKENS`。项目仅作粗估，不能精确推断计费或抵扣额度。

## DeepSeek 生成

- API base URL：`https://api.deepseek.com/v1`。
- 按用户选择保留模型名 `deepseek-v4-flash`。
- 官方价格页说明该名字仍被接受，但它是兼容别名：对应原模型已退役，请求由 `DeepSeek-V4.1-Flash-1017` 服务，并按 Flash 价格计费。不能据别名保证固定底层模型快照。
- 输出上限字段为 `max_tokens`。示例配置 `GENERATION_TOKEN_FIELD=max_tokens`。
- 流式请求支持 `stream_options.include_usage`。
- 示例显式设置 `thinking: {"type":"disabled"}`，避免默认思考模式消耗输出预算。可通过 `GENERATION_THINKING` 选择 `enabled`、`disabled` 或 `omit`；最后一项完全省略供应商扩展字段。

官方来源：[Chat Completion API](https://api-docs.deepseek.com/api/create-chat-completion)、[模型与价格](https://api-docs.deepseek.com/quick_start/pricing)。

## 兼容层

请求和响应字段参考 [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) 与 [Embeddings](https://developers.openai.com/api/reference/resources/embeddings/methods/create)，供应商差异由上述配置控制。项目使用 HTTP 客户端，不依赖某一家供应商的 SDK。

配置后先执行少量导入及一条问答，验证真实接口格式、维度、流式完成标记和用量，再执行完整导入。没有密钥时不会把模拟测试结果当成真实模型验证。
