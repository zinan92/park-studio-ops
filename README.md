# Park Studio OPS

> 开源本地多平台运营中控 — 把短视频评论与私信变成**站内本地粉丝群 → 每日 AI 日报 → 需求问卷 → 微信付费变现**的完整闭环。

**[Park Studio](https://github.com/zinan92/park-studio)**（纯内容生产与发布）的独立姊妹项目，专为「**两台 Mac 分工**」的一人公司打造：
- **Mac 2（Content）**：跑 [`zinan92/park-studio`](https://github.com/zinan92/park-studio) — 选题、写稿、剪辑、封面、多平台发布。
- **Mac 1（OPS）**：跑本仓库 **`zinan92/park-studio-ops`** — 零 FFmpeg/Whisper 重依赖，专注监控 4 平台评论与私信、经营本地粉丝群与问卷转化。

---

## 核心闭环（Owner Full Picture）

```text
短视频/笔记 → 评论 + 私信（4 平台只读聚合）
           → 站内合规承接（默认引导进对应平台本地粉丝群，零限流风控）
           → 本地粉丝群（抖音群 / 小红书群 / 视频号群 · 每日进群增量追踪）
           → 群内定期运营（自动拉取每日 AI 日报 + 定期投放需求问卷）
           → 需求问卷回流（带着真实痛点与微信号主动找你）
           → 微信三层变现（¥199 微信实战群 → 1v1 诊断咨询 → 高客单深度陪跑）
```

## 与 Park Studio 共享 Cookies（无需二次扫码）

- 如果你同一台电脑上已经登录过 `Park Studio`，`park-studio-ops` 启动时会自动检测并复用 `~/.park-studio/chrome-profile`（CDP 端口 `:9333`），**直接共享小红书、抖音、视频号、X 的全部登录态，无需重新扫码**。
- 首次启动还会自动从 `~/.park-studio/studio.db` 无损导入历史评论、私信与粉丝群记录。
- 如果是全新电脑，会自动初始化 `~/.park-ops/chrome-profile`，或用 `park-ops cookies import` 一键导入旧电脑 Cookies。

## 快速开始

```bash
git clone https://github.com/zinan92/park-studio-ops.git
cd park-studio-ops
python3 -m pip install -e .

# 启动本地运营控制台（默认 http://127.0.0.1:8792/）
park-ops serve
```

### 常用命令

```bash
park-ops serve --port 8792        # 启动 Web 控制台
park-ops sync --platform all      # 命令行只读同步 4 平台评论与私信
park-ops sync --platform xhs      # 单独同步小红书（含通知评论和@ + 陌生人私信）
park-ops migrate                  # 手动从 ~/.park-studio/studio.db 补迁历史数据
park-ops cookies export           # 导出专用 Chrome Cookies（跨 Mac 迁移）
park-ops cookies import <file>    # 导入 Cookies 到新电脑
```

## 合规与边界

- **100% 只读采集**：通过本地专用 Chrome CDP 读取评论、私信与群列表，绝不自动群发私信、绝不自动回评、绝不绕过验证码或登录校验。
- **回复前合规护栏**：自动检测微信/手机号/外链/二维码等站外导流敏感词，默认生成引导进**站内本地粉丝群**的安全话术。

## License

MIT
