# 常驻服务器部署与切换

日期：2026-12-01（北京时间）。当前阶段：部署配置已准备，尚未连接目标服务器、安装或停用 GitHub 阅读任务。系统版本和 SSH 认证仍待确认。

## 调度与补跑

`deploy/systemd/weread.timer` 在北京时间 00:00、06:00、12:00、18:00 检查任务。当天已成功执行则跳过；未运行或失败则再尝试。这里的成功是程序正常完成，不代表每日官方计时已核实。机器关机或定时器停用期间错过检查，恢复后由 `Persistent=true` 补一次检查，针对恢复当天执行，不追补历史日期。

`weread.server_runner` 通过进程文件锁防止本机并发，状态和加密会话存入 `/var/lib/weread`。只有当日每日模式成功返回并生成 `executed` 结果才写入成功标记；失败可在下一时点重试。跨日运行不标记次日已完成。每次保留独立结果目录。周六补时沿用官方累计核验与有界恢复。

定时器不依赖 GitHub Actions 排队，但仍需要服务器在线、网络可用以及用户及时扫码。系统时间与时区数据库须正确。跨主机没有分布式锁，因此不能同时开启 GitHub 和服务器的阅读调度。

## 安装前确认

确认 SSH 用户、可信主机指纹、系统版本、Python 3.12+、可用磁盘/内存及 Chromium 依赖。不要重装现有系统或清空已有服务。当前模板使用 `/opt/weread`、专用账号 `weread`、systemd 和环境文件；最终安装命令须按实际系统调整。

配置文件：

- `deploy/systemd/weread.service`：专用用户、350 分钟执行上限、0700 状态目录。
- `deploy/systemd/weread.timer`：四个检查时点，重启补检查。
- `deploy/weread.env.example`：所需环境变量名称，不包含真实密钥。

在服务器安装锁定依赖与 Playwright Chromium 后，将代码置于 `/opt/weread`，使 `weread` 用户可以读取虚拟环境、配置和浏览器文件。环境变量文件使用 `/etc/weread/weread.env`，由 root 持有并设为 0600。实际值在服务器或受保护终端中填写，不通过聊天和仓库传递。浏览器缓存应位于服务声明的 `/opt/weread/.data/browsers`。

## 验收和切换顺序

1. 检查目标服务器现有服务、系统与连通性；安装代码和依赖，暂不启用定时器。
2. 配置飞书及官方统计密钥。GitHub Secrets 不能通过 API 读回原值；须通过安全渠道在服务器重新配置。新服务器可以重新扫码生成加密会话，无需复制明文 Cookie。
3. 在没有 GitHub 账号任务运行时进行只读登录及统计检查，确认网页和通知链路。随后暂停 GitHub 阅读和扫码实测工作流，确认没有排队/运行的任务，再进行服务器完整阅读验收。
4. 使用服务启动一次完整任务，检查结果、登录态和成功标记。再次启动应跳过当天已成功任务。
5. 安装两个 unit 文件到 `/etc/systemd/system/`，执行 `systemctl daemon-reload`，验收通过后执行 `systemctl enable --now weread.timer`。使用 `systemctl list-timers weread.timer` 检查下次时间，`journalctl -u weread.service` 查看结果。
6. GitHub 状态日报只读取 GitHub 历史，不包含服务器执行结果。正式切换时停用该日报，或另行完成服务器状态报告适配；服务器每次实际阅读仍通过现有飞书机器人通知。

## 回退与维护

回退前执行 `systemctl disable --now weread.timer`，确认正在运行的 `weread.service` 已结束，再恢复 GitHub 阅读调度。不要通过删除成功标记代替正常补跑判断；人工重新阅读可能重复计时。备份 `/var/lib/weread` 和受保护的配置文件，控制访问权限；结果目录和成功标记的保留清理需纳入服务器维护。

本次新增本地测试覆盖同日去重、跨日重新执行、失败重试、持久化会话目录复用、文件锁、跨日结束和部分结果不冒充成功。systemd 日历表达式已用 `systemd-analyze calendar` 验证；真实服务器安装及完整运行仍未验收。
