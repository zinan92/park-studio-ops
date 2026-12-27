# Park Studio OPS

**简体中文** · [English](README.en.md)

> 开源本地运营中控：把小红书、抖音、视频号、X 的评论与私信收进一个收件箱，再跟进到粉丝群、日报、需求问卷和成交。

它是 **[Park Studio](https://github.com/zinan92/park-studio)** 的姊妹项目。Park Studio 负责获取流量（选题、写稿、剪辑、发布），本仓库负责承接流量。两者可以装在同一台 Mac，也可以分开装在两台。

```text
短视频/笔记 → 评论与私信（只读同步）→ 回复 → 平台内粉丝群
           → 每日 AI 日报与需求问卷 → 加微信跟进 → 成交 → 回到 Park Studio 归因
```

## 快速开始

需要 Python 3.11 以上和 Google Chrome。

```bash
git clone https://github.com/zinan92/park-studio-ops.git
cd park-studio-ops
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
park-ops serve
```

打开 `http://127.0.0.1:8794/`。

> 早期版本用的是 8792，与 Park Studio 相同，两个应用没法同时启动，所以改成了 8794。想用别的端口就加 `--port`。

### 常用命令

```bash
park-ops serve                    # 启动控制台
park-ops sync                     # 同步 4 个平台；有平台失败时退出码为 1
park-ops sync --platform xhs      # 只同步小红书
park-ops link                     # 立即与 Park Studio 同步一次线索与实收
park-ops migrate                  # 从 Park Studio 导入拆分前的历史数据，可重复运行
park-ops cookies export           # 导出登录态，换电脑时用
park-ops cookies import <文件>    # 在新电脑导入登录态
```

导出的 Cookies 文件等同于登录凭证，传到新电脑后请删除。

## 与 Park Studio 对接

| 数据 | 以谁为准 |
|---|---|
| 评论、私信、客户线索 | 本应用 |
| 作品、实收（登记了凭证的收款） | Park Studio |

本应用把线索和评论概况推给 Park Studio，取回作品清单与实收。每次改动线索后同步一次，另外每 10 分钟自动同步一次。

- **同一台电脑**：自动连接，不用配置。登录态也共用 `~/.park-studio/chrome-profile`，不用再扫码。
- **两台电脑**：在 Park Studio 那台运行 `park-studio serve --host 0.0.0.0` 和 `park-studio link`，把它的局域网地址和令牌填到本应用的「设置 → 连接 Park Studio」。令牌以明文 HTTP 传输，请只在自己信任的网络里使用。
- **不装 Park Studio**：也能单独使用，只是没有作品归因和实收。

「**预计**」按跟进阶段估算，选「已成交深度陪跑」会先填 ¥20,000，可以改。「**实收**」只来自 Park Studio 里登记了凭证的收款。

## 数字与状态怎么算

- 待回复数统计全部记录。页面一次只加载一部分，不影响数字。
- 一个平台同步失败，不影响其他平台；页面会写明哪个平台失败、原因和数据停在什么时间。
- 改过的回复会自动保存，刷新或同步后还在。没改过的建议回复会随规则更新。
- 平台没有给出评论时间时，用第一次看到它的时间。
- 视频号只能同步评论，私信请点「私信页」查看。

## 合规与边界

- **只读采集**：读取评论、私信与群列表，不自动发消息、不自动回复，也不绕过验证码或登录。遇到人工验证会停下来提示你。
- **回复提醒**：草稿里出现微信、手机号、外链等容易被限流的内容会提醒，由你决定要不要发。
- **只在本机使用**：服务没有登录，因此只接受本机访问，其他网站和局域网设备都会被拒绝。如需放在自带登录的反向代理后面，用 `PARK_OPS_TRUSTED_HOSTS=域名` 放行。
- **数据在本机**：数据库与配置在 `~/.park-ops/`。密码与令牌只保存在 `config.yaml`，不会返回给页面。
- **不抢浏览器**：Park Studio 正在用专用 Chrome 填表或采数时，本应用会等待，等不到就提示你稍后再试。

## 从早期版本升级

第一次启动会检查客户记录。早期版本导入历史数据时弄错了客户编号，还可能把客户导入两遍；新版会自动修正，修正前把数据库备份为 `~/.park-ops/ops.db.before-client-fix`。

## 项目结构

```text
src/park_ops/
├── app.py            # HTTP 接口
├── server.py         # 命令行
├── inbox.py          # 收件箱：入库、统计、草稿、处理状态
├── classify.py       # 意向分流、合规检查、建议回复
├── platforms/        # 采集：每个平台一个文件，平台改版时只改对应的那个
├── cdp.py            # 启动专用 Chrome、打开页面、Cookies
├── cdp_tab.py        # 采集用的临时标签页
├── chrome_lock.py    # 与 Park Studio 共用 Chrome 的互斥锁
├── groups.py         # 粉丝群、人数快照、打卡
├── intake.py         # 需求问卷与跟进阶段
├── clients.py        # 客户线索
├── funnel.py         # 漏斗
├── daily.py          # AI 日报文案
├── studio_link.py    # 与 Park Studio 同步
├── migrate.py        # 导入历史数据
├── db.py             # SQLite
├── security.py       # 只允许本机访问
└── static/           # 前端：原生 ES 模块，不需要构建
```

`security.py`、`chrome_lock.py` 和 `static/tokens.css` 与 Park Studio 里的同名文件相同，修改时请两边一起改。

## 测试

```bash
pip install -e ".[dev]"
pytest
```

每次推送和 PR 都会在干净环境里用 Python 3.11 与 3.13 跑一遍。测试不访问真实平台，采集脚本需要登录后手动验证。

## License

MIT
