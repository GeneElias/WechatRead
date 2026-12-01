# 研发文档：周目标恢复与调度

更新日期：2026-12-01（北京时间）。

## 模块与调用关系

| 模块 | 职责 |
| --- | --- |
| `scripts/github_trigger.py` | VPS 标准库触发器，09:00/15:00/21:00 检查，API 分页查询、进程锁和日期约束 |
| `.github/workflows/scheduled-read.yml` | 自动任务统一入口；GitHub 09:00 原生备用，串行检查并复用每日工作流 |
| `.github/workflows/daily-read.yml` | 实际阅读、手动/可复用工作流，账号任务串行，工作流上限 350 分钟 |
| `weread/cloud.py` | 恢复加密会话、官方登录、周目标、每日阅读、奖励检查、结果与会话保存 |
| `weread/features.py` | 周统计只读检查及补时调用，传递恢复回调和指定周日日期 |
| `weread/weekly.py` | 五小时目标、分段阅读、官方核验、有界恢复与跨日限制 |
| `weread/official.py` | 官方 API 密钥读取、周起点及秒数字段校验；升级提示不直接阻断有效统计 |
| `weread/feature_report.py` | 固定且不含凭据的结果文案、剩余缺口和失败阶段 |
| `weread/status_report.py` | 查询历史元数据与结果附件，报告 09:00 首轮及 15:00、21:00 补跑计划 |

## 恢复实现

`catch_up` 使用最多三次执行尝试（首次加两次恢复）。`_attempt` 负责锁内阅读与官方核验；异常返回结构化原因后释放浏览器锁。恢复回调在锁外执行，避免登录过程与阅读锁冲突。

可恢复原因是 `weekly_execution_failed`、`statistics_request_failed`、`reader_unavailable`、`login_required`。托管入口传入 `ensure_login` 回调；没有回调的登录失败不会盲目重试。恢复前等待二十秒，扫码和等待计入同一个 320 分钟预算。恢复前后检查北京时间日期和剩余预算。

每次重新进入先查询官方统计。此前确认的累计作为最低值，恢复时若新统计回退则在再次阅读前停止。汇总保留首次官方累计、最新确认累计、已完成分段的本地时长和请求计数。失败分段可能未返回计数，因此这些计数不是完整的运行审计或官方入账依据。

每日阅读另外捕获一次 `LoginRequired`；远程登录模式下重新验证后重试一次，第二次仍失败则正常报告需要登录。

## 运行边界和诊断

密钥缺失、字段无法核验、周统计回退不会因本次恢复机制而重试。连续三段无增长仍停止，不通过无限重试凑本地时长。跨日后不继续补读。

`failure_phase` 区分统计核验、网页阅读和登录恢复；`recovery_attempts` 记录恢复次数。报告按最新可确认官方值计算 `max(0, 18000 - after_seconds)`。异常原文可能包含凭据，因此不写入公开结果。

手动补读参数沿用远端既有实现：`sunday_date` 必须匹配当前北京时间周日；不匹配返回 `manual_date_mismatch`。恢复也保留此日期约束。只读模式不执行阅读。

## 历史恢复修复验证

本次修改基于远端 `74b25b8` 整合，保留官方统计兼容和指定周日补读功能。恢复修复提交 `c9c8bfe`；零点调度提交 `d10f6c2`，已推送到 `main`。

整合后本地执行 `.venv/bin/python -m pytest -q`：**70 项通过**；零点调度修改另通过状态日报的 12 项测试。覆盖临时异常与登录恢复、重查缺口、重试上限、跨日停止、统计回退、每日登录重试及远端已有周日日期限制。另通过 `git diff --check`。

[GitHub 自动测试](https://github.com/GeneElias/WechatRead/actions/runs/46287335953)验证部署版本。以上测试使用虚构会话与拦截页面，不证明真实账号下一次周六运行必然达标。

## 尚未确定的问题

11 月 28 日原始失败的详细日志与附件未能下载，不能把“登录失效”断言为唯一根因。此次修复覆盖已经发现的恢复缺口；真实网站计时、页面变化和后续完整周六运行仍需观察。

## 外部触发架构（2026-12-01）

新增标准库脚本 `scripts/github_trigger.py` 和统一工作流 `scheduled-read.yml`；原生 cron 从 `daily-read.yml` 移到该入口。外部 Token 只需指定仓库 Actions 读写；GitHub 内部检查用只读自动 Token。入口串行检查，复用原阅读工作流，不迁移账号密钥。阅读步骤成功后显式写入 job 步骤标记；只读与周日补读不写该标记，避免误去重。状态日报增加新入口并区分入口跳过与真实执行。

撤回 `weread/server_runner.py` 及其专用 systemd 模板，新增外部触发 unit、timer、环境变量模板和一次安装回滚脚本。部署边界和验收见[外部触发文档](server-deployment.md)。


## 当前调度、部署与验证

调度周期按 `(北京时间 - 9 小时).date()` 计算。只接受当前周期日期的请求；读取最近两天相关工作流，先排除当前入口自身，再检查是否存在活动任务。只有实际阅读步骤和“确认每日阅读执行完成”标记均成功，且所属 job/workflow 成功，才抑制当前周期补跑。只读、专项周日补读、失败以及仅 gate 检查不算完成。

VPS 本地文件锁防止本机重复调用，GitHub 入口并发组串行执行检查，原阅读账号并发组继续串行执行浏览器任务。两层检查降低 API 请求到执行之间重复提交的风险；手动直接运行每日工作流仍需避免与其他入口同时操作。

`6e08624` 发布外部入口并撤回服务器阅读执行代码：本地完整 **78 项测试通过**，[GitHub 自动测试](https://github.com/GeneElias/WechatRead/actions/runs/46588558529)成功，[实际阅读验收](https://github.com/GeneElias/WechatRead/actions/runs/46588576439)成功。`4fff740` 增加安全的 HTTP 401/403/404/429 诊断；不输出 Token、响应正文或原始异常 URL。`100c92e` 调整为最终三个时点及 09:00 周期，相关 **28 项测试通过**，覆盖周期边界和跨午夜不重复。`bbcd821` 增加日志保留，安装器相关 **6 项测试通过**；各批次验证范围不同，不把较早全量测试表述为最新版本全量验收。

服务器安装结果由用户提供的终端输出确认：GitHub 访问验证通过，首次决策 `done`，专用旧环境清理与新 timer 安装结束成功。旧 reader unit 不存在的 stop/disable 提示属于清理不存在资源，不是新触发器安装失败。随后已同步最终 timer 与日志配置。目标服务器的 SSH 在本会话未直连成功，这些远端验收依据用户回传输出，而不是代理直接执行。

## 日志与维护

`weread-trigger.service` 使用 `LogNamespace=weread-trigger`。专用 journald 配置为 `MaxRetentionSec=7day`、`MaxFileSec=1day`、`SystemMaxUse=16M`、`RuntimeMaxUse=8M`。`weread-log-cleanup.timer` 每小时运行 rotate/vacuum，按归档文件清理；并非逐条精确到秒过期。清理定时器已从服务器 NEXT/LAST 输出确认启用；尚无满七天观察数据。

```bash
journalctl --namespace=weread-trigger -u weread-trigger.service -n 30 --no-pager
systemctl list-timers --all --no-pager --full weread-trigger.timer weread-log-cleanup.timer
```

默认 journal 中的旧记录及 systemd 启停元数据不受独立清理器管理。实际阅读报告和附件继续由 GitHub 保存。服务配置、凭据路径、更新与暂停方式见[外部触发部署](server-deployment.md)。


## 每日官方计时修复（2026-12-01）

此前出现本地阅读 360 秒、手机今日累计仅两分钟；旧程序成功记录不足以证明日目标完成。现在托管配置开启官方今日分桶核验：读取并校验本周 `readTimes` 中北京时间今日零点的秒数，不用周总量、运行时长或请求数替代。该官方字段包含阅读/收听，统计缺失或格式不符明确报告未确认。

不足五分钟时最多每两分钟核验一次，按剩余缺口补读，受八分钟运行预算、连续两段无官方增长及跨日停止限制。缺少今日分桶时仅允许一分钟初始阅读后再次查询；仍缺失则停止本次。未达标或无法核验的任务返回部分执行/失败，不生成新的“官方今日阅读目标已核实”步骤标记，后续轮次可以重试。旧“确认每日阅读执行完成”步骤不再抑制新入口补跑。

GitHub 运行使用新版本即可；VPS 的去重脚本需同步源码后才会忽略历史旧标记，定时器和 Token 不变：

```bash
cd /opt/weread && git pull --ff-only origin main
```

此修复不等于已查清两分钟入账的唯一根因，真实运行结果仍以新报告中的官方今日累计为准。


2026-12-01 [部署后的真实补读验收](https://github.com/GeneElias/WechatRead/actions/runs/46632759292)成功：官方今日累计由 150 秒（2分30秒）增加到 300 秒（5分钟），本次本地阅读 210 秒，报告 `confirmed_by_official`，飞书通知已发送。修复版本本地 98 项测试通过，GitHub 自动测试通过。该证据确认本次已达标，不代表以后所有运行必然计时成功；VPS 仍须同步新的去重脚本。
