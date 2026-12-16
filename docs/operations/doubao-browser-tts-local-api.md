# 本机程序调用豆包浏览器朗读

本文供同一台机器上的其他程序调用现有豆包网页朗读功能。后端负责创建任务，Celery worker 使用浏览器完成朗读和音频捕获，调用方最后下载 WAV。整个过程是异步的；提交请求不会直接返回音频。

## 接入地址与运行条件

- 后端示例地址：`http://127.0.0.1:5001`。如果本机后端使用其他端口，以实际地址为准。
- 调用方应使用 `127.0.0.1` 直连后端，不经过反向代理或其他机器。
- 后端、Redis、数据库和监听 `doubao_browser_tts` 队列的 Celery worker 均须运行。worker 还需要可用的 Chrome profile、豆包登录态和项目自带的音频捕获扩展。
- 本地开发配置中，`AUTH_MODE=local` 且 `LOCAL_AUTH_BYPASS=true` 时，**直接来自回环地址**的请求可不带令牌。生产配置或关闭该选项时，所有下述接口均需 `Authorization: Bearer <JWT>`。不要依赖代理转发来获得本地免登录；带 `X-Forwarded-For` 或 `X-Real-IP` 的请求不会走本地绕过。

可先请求 `GET /api/doubao-tts/status` 检查配置。`data.provider.configured=true` 表示浏览器 profile 路径和扩展路径满足配置检查，**不代表** worker 正在运行或豆包登录有效。该状态接口也需要符合上述鉴权条件。

## 最小调用流程

以下示例适用于启用了本地免登录的开发环境。若需要 JWT，给每条 `curl` 命令加上 `-H "Authorization: Bearer $TOKEN"`。

### 1. 提交文本

```bash
curl --fail-with-body -sS 'http://127.0.0.1:5001/api/doubao-tts/jobs' \
  -H 'Content-Type: application/json' \
  -d '{"text":"这里是需要朗读的文本。","metadata":{"source":"my-local-program"},"reuse_completed":true}'
```

请求字段：

| 字段 | 要求 | 含义 |
| --- | --- | --- |
| `text` | 必填，非空字符串 | 要朗读的正文。默认最长 5000 个字符，可由 `DOUBAO_BROWSER_TTS_MAX_TEXT_LENGTH` 调整。 |
| `metadata` | 可选，对象 | 调用方自定义标识；不要放密钥。 |
| `reuse_completed` | 可选，默认 `false` | 为 `true` 时，优先复用**同一用户**此前相同文本且 WAV 仍存在的已完成任务。 |

普通提交成功时，HTTP 状态码为 200，响应示例：

```json
{
  "success": true,
  "job_id": "任务 ID",
  "status": "queued",
  "data": {"job_id": "任务 ID", "status": "queued", "celery_id": "Celery 任务 ID"}
}
```

如果命中 `reuse_completed`，响应的 `status` 为 `succeeded`，`reused` 为 `true`，`data` 为已完成任务详情。调用方应始终读取顶层 `job_id` 和 `status`，不要假设每次都是 `queued`。未开启复用时，重复提交会创建新任务。

### 2. 查询任务

将上一步的 `job_id` 代入：

```bash
curl --fail-with-body -sS \
  'http://127.0.0.1:5001/api/doubao-tts/jobs/任务 ID'
```

响应的顶层和 `data` 中都包含任务字段。调用方只需使用以下字段：

| 字段 | 含义 |
| --- | --- |
| `status` | `queued`、`running`、`succeeded`、`failed`、`blocked` 或 `canceled`。 |
| `progress` | 进度数字，仅供展示；完成以 `status` 为准。 |
| `error` | 失败原因；成功时通常为空。 |
| `audio.download_url` | 成功后可用的相对下载路径。 |

建议每隔几秒轮询一次，直到进入终态。`succeeded` 后下载；`failed` 或 `canceled` 时记录 `error`。`blocked` 通常表示豆包页面遇到人机验证，需要先在对应浏览器 profile 中人工处理，再考虑调用 `POST /api/doubao-tts/jobs/{job_id}/retry`；不要无限自动重试。

### 3. 下载 WAV

```bash
curl --fail-with-body -L \
  'http://127.0.0.1:5001/api/doubao-tts/jobs/任务 ID/download' \
  -o doubao-reading.wav
```

也可以把查询结果中的 `audio.download_url` 拼到后端地址后下载。下载接口需要与提交、查询相同的鉴权方式。文件不存在时返回 404；音频格式是 `audio/wav`，文件名默认为 `{job_id}.wav`。

## 错误与使用边界

- `401`：当前请求未通过登录检查。核对是否为直连 `127.0.0.1`、本地免登录配置或 Bearer 令牌。
- `400`：文本为空、超过长度限制、`metadata` 不是对象，或浏览器 TTS 配置不完整。
- `502`：创建数据库任务后，向 Celery 队列投递失败。
- `404`：任务不存在、不属于当前用户，或对应 WAV 文件已不存在。
- 任务成功不等于文件永久保存；调用方应及时下载并自行管理副本。
- 查询接口目前还返回 `raw_params`、`raw_result` 和日志；调用方只使用上表所列字段即可，不要把完整响应转发给其他服务。
- 每个浏览器 profile 的 worker 串行处理任务。排队时间和实际合成时间取决于文本长度、worker 数量及豆包网页状态；调用方应设置自己的总等待超时。

## 相关实现

- 接口：`src/backend/api/doubao_browser_tts.py`
- 浏览器捕获：`src/backend/services/doubao_browser_tts.py`
- Celery 任务：`src/backend/tasks/doubao_browser_tts.py`
- 本机 worker 启动脚本：`scripts/dev/run-celery-doubao-browser-tts.sh`
- 手工测试页面：`http://localhost:8888/doubao-browser-tts-test.html`
