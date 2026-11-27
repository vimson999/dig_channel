# 发送邮件接口

通过项目当前配置的 SMTP 账号发送一封邮件。收件人固定为 `27518653@qq.com`，调用方只需提供主题和正文。

## 接口

```http
POST http://127.0.0.1:5001/api/v1/emails/send
Authorization: Bearer <管理员访问令牌>
Content-Type: application/json
```

接口使用项目现有鉴权规则，需要已登录的管理员账号。访问令牌可通过 `POST /api/v1/auth/login` 获取。

## 请求参数

| 字段 | 类型 | 必填 | 约束 |
| --- | --- | --- | --- |
| `subject` | string | 是 | 1–200 字符；不能包含换行符 |
| `body` | string | 是 | 1–10000 字符；不能全为空白 |

请求示例：

```json
{
  "subject": "任务完成通知",
  "body": "今天的处理已完成。"
}
```

## 调用示例

先登录获取管理员访问令牌：

```bash
curl -sS -X POST 'http://127.0.0.1:5001/api/v1/auth/login' \
  -H 'Content-Type: application/json' \
  -d '{"username":"你的用户名","password":"你的密码"}'
```

从返回 JSON 的 `access_token` 字段取出令牌，设置到环境变量后发送邮件：

```bash
export EMAIL_API_TOKEN='登录接口返回的 access_token'

curl -sS -X POST 'http://127.0.0.1:5001/api/v1/emails/send' \
  -H "Authorization: Bearer $EMAIL_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"subject":"任务完成通知","body":"今天的处理已完成。"}'
```

## 响应

发送成功时返回 HTTP `200`：

```json
{
  "success": true,
  "data": {
    "sent": true,
    "to": "27518653@qq.com"
  }
}
```

## 常见错误

| HTTP 状态 | 含义 |
| --- | --- |
| `400` | 请求体不是 JSON 对象，或主题/正文缺失、格式不符合要求 |
| `401` | 未登录或访问令牌无效 |
| `403` | 当前账号不是管理员 |
| `502` | SMTP 发送异常 |
| `503` | 邮件通知未启用或 SMTP 配置不完整 |

生产环境可能按项目安全规则将未授权请求隐藏为 `404`。
