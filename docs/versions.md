# 版本与回滚指南

整理日期：2026-12-01。此前代码已逐次提交 Git；现为本次会话的重要快照补充带说明标签和 GitHub Release。版本号用于定位历史，并不表示历史版本没有已知问题。标签固定到当时提交，不移动或覆盖。

最新修复版本：**v0.6.5**（代码测试验证，新的周六全程仍待真实运行观察）；此前官方每日五分钟实测版本为 **v0.6.1**。GitHub 实际阅读和 VPS 触发脚本是两处部署；回滚其中一处不会自动回滚另一处。

| 标签 | 提交 | 内容及限制 |
| --- | --- | --- |
| [v0.1.0](https://github.com/GeneElias/WechatRead/releases/tag/v0.1.0) | `74b25b8` | 原有周目标与指定周日补读。历史基线；每日目标尚未按官方今日累计核验。 |
| [v0.2.0](https://github.com/GeneElias/WechatRead/releases/tag/v0.2.0) | `c9c8bfe` | 周六补时中断恢复。增加有界恢复、登录恢复和剩余缺口报告；历史版本，仍按程序成功判断日任务完成。 |
| [v0.2.1](https://github.com/GeneElias/WechatRead/releases/tag/v0.2.1) | `d10f6c2` | 每日零点调度。改为北京时间零点；旧时间方案，已被 09:00/15:00/21:00 替代。 |
| [v0.2.2](https://github.com/GeneElias/WechatRead/releases/tag/v0.2.2) | `d214186` | 产品研发文档与决策记录。文档快照；运行行为与 v0.2.1 相同。 |
| [v0.3.0-preview](https://github.com/GeneElias/WechatRead/releases/tag/v0.3.0-preview) | `44143d7` | 服务器直接阅读方案（已撤回）。仅历史追溯；这是后来撤回的服务器执行阅读方案，不适合当前外部触发架构。 |
| [v0.4.0](https://github.com/GeneElias/WechatRead/releases/tag/v0.4.0) | `6e08624` | 外部触发器与 GitHub 统一入口。执行留在 GitHub，VPS 仅触发，支持去重；历史版本按程序成功去重，可能在官方时长不足时跳过补跑。 |
| [v0.4.1](https://github.com/GeneElias/WechatRead/releases/tag/v0.4.1) | `4fff740` | 安装器 GitHub 权限诊断。安装失败时输出安全的 HTTP 状态提示；沿用旧日目标完成判定。 |
| [v0.5.0](https://github.com/GeneElias/WechatRead/releases/tag/v0.5.0) | `100c92e` | 09点首轮及15点21点补跑。确定最终三个时点和上午09点起算的周期；沿用旧日目标完成判定。 |
| [v0.5.1](https://github.com/GeneElias/WechatRead/releases/tag/v0.5.1) | `bbcd821` | 触发器日志7天与16MiB限制。独立 journal namespace，每小时轮转清理；沿用旧日目标完成判定。 |
| [v0.5.2](https://github.com/GeneElias/WechatRead/releases/tag/v0.5.2) | `f1ec0b6` | 外部触发器部署验收文档。记录服务器验收和最终日志策略；运行行为与 v0.5.1 相同。 |
| [v0.6.0](https://github.com/GeneElias/WechatRead/releases/tag/v0.6.0) | `c814bae` | 官方今日五分钟核验与补读。引入今日分桶统计、缺口补读和官方达标标记。98项本地测试及 GitHub 自动测试通过；真实补读由150秒达到300秒。 |
| [v0.6.1](https://github.com/GeneElias/WechatRead/releases/tag/v0.6.1) | `e06d3c2` | 官方五分钟实测与通知文案。当前已验收版本。修正飞书官方达标文案，记录真实验收；用户已确认 VPS 同步至此提交。 |
| [v0.6.2](https://github.com/GeneElias/WechatRead/releases/tag/v0.6.2) | 发布标签定位 | 周补时两分钟分段、章末推进、跨日保护、周六五小时标记及诊断；不是上周补记。 |
| [v0.6.3](https://github.com/GeneElias/WechatRead/releases/tag/v0.6.3) | 发布标签定位 | 当天统计缺失时等待复查，仍须官方确认。 |
| [v0.6.4](https://github.com/GeneElias/WechatRead/releases/tag/v0.6.4) | 发布标签定位 | 每日阅读末段预留核验时间。 |
| [v0.6.5](https://github.com/GeneElias/WechatRead/releases/tag/v0.6.5) | 发布标签定位 | Actions 每日核验预算增至 20 分钟。 |

## 选择版本

`v0.6.0` 及以后才按官方今日累计核验五分钟。回退到更早版本会重新引入“本地运行成功、官方时长不足却跳过补跑”的风险。`v0.3.0-preview` 属于已撤回架构，不用于当前 VPS 轻量触发器。时间、日志配置变化和 Token/会话兼容也要一并核对。

## 回滚 GitHub 上的执行版本

自动工作流使用默认分支 `main`；仅创建标签或让 VPS checkout 标签，不会改变 GitHub 默认执行代码。应在工作区干净、保留现有修改后，将目标快照作为新的回滚提交推到 `main`，不改写历史、不强推。示例回滚至当前已验收快照：

```bash
git fetch origin --tags
git switch main
git pull --ff-only origin main
git status --short
# 确认没有未提交修改后再执行：
git restore --source=v0.6.1 --staged --worktree -- .
git diff --cached --stat
git commit -m "Restore v0.6.1 snapshot"
git push origin main
```

如果已经与目标相同，会没有可提交差异，属于正常情况。回滚前暂停自动触发并等待已有阅读结束；回滚后检查 Actions 测试和工作流是否启用，再恢复触发。回滚工作流文件可能改变原生计划，不能只检查应用源码。

## 回滚 VPS 触发脚本

先暂停触发 timer 并等待正在运行的 trigger 结束，确认仓库没有未保存修改，再切换已选标签。此操作不改变 GitHub 阅读版本：

```bash
systemctl stop weread-trigger.timer
systemctl is-active weread-trigger.service
cd /opt/weread
git status --short
git fetch origin --tags
git switch --detach v0.6.1
```

确认运行中的 service 已结束后，再按该版本部署文档更新需要变更的 unit/timer/journal 配置，执行 `systemctl daemon-reload` 并恢复 timer。不要重跑首次安装器覆盖既有 Token；凭据不在 Git 仓库中。只有源码脚本发生变化时无需重装 unit；切换时间或日志策略时必须同步相应系统文件。

回到最新版使用 `git switch main && git pull --ff-only origin main`，核对系统配置后恢复 timer。Detached HEAD 状态不能直接使用普通 pull 当作升级流程。

## Git 不包含的内容

标签和 Release 不备份 GitHub Secrets、VPS Token、加密会话缓存、数据库、系统 journal 或已有 systemd 配置。源码回滚不会恢复这些数据。任何配置备份均须独立保护，不提交凭据。首次回滚前应记录当前 GitHub/VPS 提交及已安装 timer 时间，以便再次恢复。
