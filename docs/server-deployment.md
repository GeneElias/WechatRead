# 外部触发器部署（替代服务器执行阅读）

更新：2026-12-01（北京时间）。用户确认的架构：服务器只定时调用 GitHub；阅读代码、浏览器、微信读书登录态、飞书和官方统计密钥均留在 GitHub Actions。此前的服务器阅读执行方案已撤回。

## 结构与时间

服务器 systemd timer → `scripts/github_trigger.py` → GitHub `scheduled-read.yml` → 去重检查 → 复用 `daily-read.yml` 阅读流程。

北京时间 09:00 首轮发起，15:00、21:00 检查补跑；重启后由 `Persistent=true` 补一次当日检查。GitHub 原生 09:00 计划迁至同一个入口作为备用，避免两条独立的自动阅读链路。GitHub runner 分配仍可能延迟。

检查最近两天三个账号相关工作流（定时入口、每日阅读、扫码实测）的记录，包括跨日运行。存在排队/运行/等待任务就跳过。只有当前调度周期内实际阅读步骤和成功标记均成功、所属 job 与 workflow 成功，才视为程序已执行；只读检查、周日专项补读和仅入口检查不算完成。官方每日计时是否达标仍单独报告。过期日期请求跳过。

服务器调用有本地文件锁；GitHub 入口以独立并发组串行检查，账号阅读沿用原有并发组。API 查询失败时退出报错，不猜测已成功，也不盲目重复提交。手动直接运行每日阅读仍保留，使用时应避免同时操作多个入口。

## 服务器需要什么

只需系统 Python 3.11+、systemd、Git 和一个 GitHub fine-grained Token：仅选 `GeneElias/WechatRead`，Repository permissions 的 **Actions: Read and write**，Metadata 为默认读取。设置适当有效期并在到期前更新。Token 存于 root 持有、权限 0600 的 `/etc/weread-trigger/trigger.env`，不经聊天、仓库或命令行传递。专用进程账号为 `weread-trigger`。

无需 Chromium、项目虚拟环境、飞书 Webhook、签名密钥或微信读书 API Key。触发器不调用微信读书，也不发送飞书消息。

## 一次安装及旧方案回滚

在服务器已有 root SSH 终端执行：

```bash
cd /opt/weread
git pull --ff-only origin main
python3 scripts/install_trigger.py
```

出现隐藏输入提示时粘贴上面的 Token。安装器先检查 GitHub 读取权限，再回滚专用旧环境，最后首次检查并启用新 timer。首次检查可能触发真实阅读，仍由 GitHub 和现有飞书完成。

安装器只接受本项目旧 unit，遇到同名未知服务会停止。清理旧 `weread.service/timer`、项目 `.venv`、下载的浏览器、`/opt/weread-tools`、`/opt/weread-python`、`/var/lib/weread` 及 `/etc/weread/weread.env`；原专用账号 home 匹配时移除 `weread` 用户。保留源码仓库、系统 Python、Git 和其他系统软件，以及不确定是否共享的 `/root` uv 安装。旧配置含密钥，不打印或提交。

若已有触发器配置，安装器停止而不覆盖。排错时先查看服务日志和当前安装状态，避免重复输入和覆盖凭据。尚未具备服务器认证/控制能力时，只能发布仓库文件，不能将其表述为已安装到服务器。

## 验收与维护

```bash
systemctl list-timers weread-trigger.timer --no-pager
journalctl --namespace=weread-trigger -u weread-trigger.service -n 20 --no-pager
systemctl start weread-trigger.service
```

日志只包含日期、决策或安全的错误类型，不包含 Token。决策 `dispatched` 只代表 GitHub 接受请求，不能代表阅读已成功。需在 GitHub 定时入口检查实际开始、结束和结果。原飞书 GitHub 状态日报继续使用，已支持新入口并排除仅检查的跳过记录。

暂停外部触发用 `systemctl disable --now weread-trigger.timer`；GitHub 原生备用仍可能执行。完全暂停自动阅读可设置仓库变量 `WEREAD_ENABLED=false`。轮换 Token 时在服务器修改受保护环境文件，随后手动启动一次检查。

## 当前验收范围

本地测试覆盖重复提交防护、实际阅读成功判定、跨日和日期约束、分页及日报跳过检查；日历表达式已验证。仓库发布与服务器真实安装是两个状态，后者须以目标主机安装结果为准。

## 已安装服务器更新时间

初次安装已从服务器输出确认成功，首次检查为 `done`，没有重复阅读。最新时间为 09:00、15:00、21:00，以北京时间 09:00 到次日 09:00 为一个去重周期。已安装主机无需重跑安装器或重新填写 Token，更新代码并覆盖 timer 后重载即可：

```bash
cd /opt/weread && git pull --ff-only origin main && install -m 644 deploy/trigger/weread-trigger.timer /etc/systemd/system/weread-trigger.timer && systemctl daemon-reload && systemctl restart weread-trigger.timer && systemctl list-timers --all --no-pager --full weread-trigger.timer
```

更新服务器前，已安装 timer 仍按旧时间检查，不能仅凭仓库发布认定目标主机已切换。

## 触发器日志保留

触发器应用输出使用独立 journald namespace `weread-trigger`，保留时间上限设为 7 天、磁盘容量上限 16MiB（内存 journal 上限 8MiB），容量紧张时可能提前删除旧日志。每小时轮转并按时间/容量清理，不影响其他系统服务的 journal。systemd 主服务的启动停止元数据仍遵从主机默认 journal 策略。清理按轮转文件执行，不是逐条日志精确到秒删除。

新配置安装前产生的旧触发器日志仍在系统默认 journal，不会被独立清理器删除。避免为清理这些少量历史记录而清空其他服务日志。

截至 2026-12-01，用户回传输出已确认最终阅读检查 timer 与日志清理 timer 均已更新启用。详细证据和仍待观察的边界见[研发文档](development.md)及[对话记录](conversation-log.md)。


## 每日官方计时修复（2026-12-01）

此前出现本地阅读 360 秒、手机今日累计仅两分钟；旧程序成功记录不足以证明日目标完成。现在托管配置开启官方今日分桶核验：读取并校验本周 `readTimes` 中北京时间今日零点的秒数，不用周总量、运行时长或请求数替代。该官方字段包含阅读/收听，统计缺失或格式不符明确报告未确认。

不足五分钟时最多每两分钟核验一次，按剩余缺口补读，受八分钟运行预算、连续两段无官方增长及跨日停止限制。缺少今日分桶时仅允许一分钟初始阅读后再次查询；仍缺失则停止本次。未达标或无法核验的任务返回部分执行/失败，不生成新的“官方今日阅读目标已核实”步骤标记，后续轮次可以重试。旧“确认每日阅读执行完成”步骤不再抑制新入口补跑。

GitHub 运行使用新版本即可；VPS 的去重脚本需同步源码后才会忽略历史旧标记，定时器和 Token 不变：

```bash
cd /opt/weread && git pull --ff-only origin main
```

此修复不等于已查清两分钟入账的唯一根因，真实运行结果仍以新报告中的官方今日累计为准。
