# Tailscale 协调连接修复与数据链路抖动

- 时间：2026-11-30，Asia/Shanghai。
- 状态：协调连接已恢复；数据链路仍抖动，整体 OPEN / OBSERVING。
- 本轮未重启 Tailscale、Web、Worker、PgBouncer，未切换数据库或 Redis 地址。

## 已实施的修复

本机使用 Tailscale Standalone 1.96.5，bundle 为 `io.tailscale.ipn.macsys`。
macOS 系统 HTTP/HTTPS 代理为 `127.0.0.1:7897`，但 Tailscale 的
`UseSystemProxy` 偏好没有设置。协调服务直连两次在 3–4 秒超时，显式使用本机代理
可完成 TLS 并返回 HTTP 302。Tailscale 自身为 Running，但 Self.Online=false，
Health 报协调服务不可达；已有数据库 UDP 直连仍可使用。

本轮仅修改一个偏好并刷新策略：

```sh
defaults write /Users/v9/Library/Preferences/io.tailscale.ipn.macsys.plist UseSystemProxy -bool true
tailscale syspolicy reload
```

随后实际观测到 Self.Online=true、Health=[]；daemon 日志出现
`tshttpproxy: CONNECT response from http://127.0.0.1:7897` 和 `200 Connection established`。
无需断开隧道。此处记录本机此次生效结果，不保证其他版本的偏好均能动态应用。
原有启动依赖门禁也从 exit 3（self offline）转为 exit 0。

依据：官方 [1.88.1 更新说明](https://tailscale.com/changelog#2025-09-11)引入
`UseSystemProxy`；[macOS 配置文档](https://tailscale.com/docs/integrations/mdm/mac)
要求 Standalone 使用显式 plist 路径，并提示部分配置可能需要重启客户端及扩展。

## 尚未解决的数据链路问题

协调状态恢复不等于传输链路稳定：

- 21:59 的五次 Tailscale ping 中三次超时，其余两次直连约 30ms。
- 22:02 左右普通 ping 到 Tailscale 服务端为 10% 丢包，收到的包为 31–230ms。
- 同时到家庭路由器 192.168.0.1 无丢包，但延迟 2–215ms；国内公网探测 9–221ms。
- 公网 SSH 十次 TCP 建连全部成功，但有一次约 1045ms；私网数据库端口也有近秒级尖峰。
- Wi-Fi 当前为 channel 1、2.4GHz、20MHz，信号/噪声约 -63/-92dBm。

这些证据支持继续对照本地无线网络和远端路径，不能直接下结论为“运营商封 UDP”，
也不能承诺改用 SSH 会稳定。需要在有线或明确的 5GHz 网络下用同一套探测复测。
初轮尚未获得远端 SSH 登录方式；22:20 后取得用户提供的密钥路径并完成服务端核查，见下文。
腾讯云控制台安全组配置未直接读取，服务端防火墙未修改。

## 防止误判为健康

新增只读诊断：

```sh
venv/bin/python scripts/diagnostics/network_runtime_health.py --timeout 4
```

输出上海时间的 JSON，分别检查协调状态、目标路由、实际 Tailscale ping 路径及丢包、
本地 PgBouncer、直连 PostgreSQL、三个 Redis 逻辑依赖。每个协议探测有子进程墙钟
截止时间，只执行 SELECT 1 或 PING。凭据经 stdin 传给子进程，不出现在命令行或报告中。

退出码 0 表示本次样本全部通过，2 表示异常、超时或超过延迟阈值。默认阈值 500ms，
可用 `--slow-ms` 调整。PostgreSQL 单独判断建连和查询；Redis 为含建连认证的冷 PING。
`reachable=true` 与 `slow=true` 可以同时出现，表示协议成功但延迟高。Relay 元数据
不用于推断真实中继；实际使用中继本身不会直接判失败。

这是一次性诊断工具，没有安装后台监控或自动重启。不能用单次 exit 0 宣告故障永久关闭。
12 项新增测试及 5 项原有 boot guard 测试通过；包含真实子进程超时、凭据保护、
控制/数据平面区分和慢握手检出。

现场记录位于 `runtime/network-repair/2026-11-30/`，含偏好原值和后续脱敏诊断 JSON。

## 回滚与下一步

原偏好不存在，如需回滚本次改动：

```sh
defaults delete /Users/v9/Library/Preferences/io.tailscale.ipn.macsys.plist UseSystemProxy
tailscale syspolicy reload
```

回滚可能再次使协调服务不可达；之后必须复查 Online/Health 和协议探测。当前保留已验证
可用的系统代理设置。后续顺序：有线/5GHz 对照 → 取得服务器登录方式并检查 UDP/防火墙
与服务端 netcheck → 必要时验证国内备用通道 → 真实并发负载及完整观察窗口验收。

## 22:12–22:14 继续验证

保持原 2.4GHz 网络、未再变更任何配置。同步采样约 21 秒：

| 探测 | 成功数 | 中位数 | 最大值 |
| --- | --- | --- | --- |
| Tailscale 地址 ICMP | 40/40 | 32.5ms | 118.7ms |
| 国内公网 ICMP | 40/40 | 13.2ms | 57.6ms |
| 家庭路由器 ICMP | 39/40 | 3.5ms | 60.1ms |
| 公网 SSH TCP 建连 | 10/10 | 30.8ms | 44.5ms |
| PgBouncer 持久连接 SELECT 1 | 15/15 | 63.9ms | 96.7ms |
| Redis 持久连接 PING | 15/15 | 32.6ms | 200.1ms |

路由器一次 ICMP 未回复，但同轮远端探测全部收到，不能将路由器的 ICMP 丢失直接
归因成无线转发丢包。网卡 8 秒计数差没有收发错误，也未见本机大流量占满链路的迹象；
这不能排除其他终端或上游网络负载。

随后四个并发数据库连接完成 20 次 SELECT 1，0 错误，中位数 99.7ms、最大 103.5ms。
并发 HTTP 检查全部 200：health 22.7ms、分类 219.9ms、充电看板 534.7ms。
22:14:05 再查 Self.Online=true、Health=[]，UseSystemProxy=1 仍生效。

本轮未复现严重退化。不能据此声称已经永久根治，也没有证据支持继续盲调连接池、
超时或无线设置。待获得网络对照条件或远端登录方式后，继续排查剩余边界。

## 22:20 后远端核查与隔离备路测试

使用用户指定的 ubuntu 账号、密钥路径和 `IdentitiesOnly=yes`，配合
`BatchMode=yes`、`StrictHostKeyChecking=yes` 成功登录 121.4.126.31。
未读取或发送私钥内容；远端全部为只读诊断，没有修改防火墙或重启服务。

- 远端 Tailscale 1.104.6，Running、Online=true、Health=[]，服务自 11-12 持续运行，NRestarts=0。
- `0.0.0.0:41641` 和 `[::]:41641` 均有 UDP 监听。
- UFW 简表虽未单列 41641，但有效 INPUT 链先经过 YJ-FIREWALL-INPUT，再进入 ts-input，
  然后才进入 UFW。YJ 的 582 条规则均限定目的端口 22。
- ts-input 明确存在 `-p udp --dport 41641 -j ACCEPT`，计数器已接受约 1.82 亿包。
  不存在“只看 UFW 列表缺少 41641，因此断言它未放行”的依据。
- 远端 netcheck：UDP=true、MappingVariesByDestIP=false；反向到 Mac 的 5 次探测
  全部直连，44–153ms。
- 对来自本次 Mac 公网出口的 UDP 41641 抓取包头摘要：30 包中 14 包入站、16 包出站，
  抓包内核丢弃 0。证明当前出口的双向数据能实际穿过云网络和服务器防火墙；不能据此推断
  所有来源地址的云安全组规则或历史时段均相同。
- vmstat CPU idle 97%–99%，没有 swap in/out；UDP 累计 RcvbufErrors/SndbufErrors 均为 0，
  无依据增大缓冲区或把服务器负载当作当前根因。

仍存在的风险：远端日志在 22:16–22:20 记录 Hong Kong DERP connection reset，以及
Seattle DERP 建连超时和短暂 no-derp-connection 告警，之后重连恢复。远端 netcheck
此时最近中继为 San Francisco，约 151ms。该证据支持“直连失效时的海外备用路径不稳定”，
但不证明本次已建立的业务连接正在走海外中继。

另建立仅绑定本机随机回环端口的临时 SSH 转发，目标为服务器自身
127.0.0.1:5432/6379。保留原 PostgreSQL TLS 参数、Redis 认证及 DB7/8/9，仅执行
SELECT 1/PING；没有切换应用配置、重投任务或启动额外 Worker。

| 服务 | Tailscale | 临时 SSH |
| --- | --- | --- |
| PostgreSQL 建连 / SELECT 1 | 323 / 32ms | 264 / 33ms |
| Redis cache 冷 PING | 589ms | 342ms |
| Redis broker 冷 PING | 311ms | 431ms |
| Redis result 冷 PING | 308ms | 331ms |

全部认证及协议测试通过，临时 SSH 进程已终止、端口已释放。这只是备路初验，尚未覆盖
全量 Worker 长时间运行；8 月曾有完整负载下失败记录，因此不能据此自动将 SSH 切成正式链路。
当前保留正常 Tailscale 直连。防复发下一步需在故障网络复现并观察真实负载，再决定是否
部署国内中继或实施经过负载验证的 SSH 切换。

现场脱敏证据：`remote-inspection.jsonl`、`remote-firewall-effective.jsonl`、
`udp-capture-summary.json`、`ssh-fallback-comparison.json`，均位于本次 runtime 记录目录。
