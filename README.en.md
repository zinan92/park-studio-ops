# Park Studio OPS

[简体中文](README.md) · **English**

> Local, open-source operations cockpit: one inbox for comments and DMs from Xiaohongshu, Douyin, WeChat Channels and X, followed through to fan groups, a daily newsletter, surveys and sales.

The sister project of **[Park Studio](https://github.com/zinan92/park-studio)**. Park Studio wins the traffic (ideas, scripts, editing, publishing); this repo handles what comes back. Run both on one Mac or on two.

## Quick Start

Requires Python 3.11+ and Google Chrome.

```bash
git clone https://github.com/zinan92/park-studio-ops.git
cd park-studio-ops
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
park-ops serve
```

Open `http://127.0.0.1:8794/`.

> Early versions used 8792, the same as Park Studio, so the two could not run together. Use `--port` to pick another.

```bash
park-ops sync [--platform xhs]    # sync all platforms, or one; exits 1 if any fails
park-ops link                     # sync leads and money received with Park Studio now
park-ops migrate                  # import pre-split history from Park Studio; safe to repeat
park-ops cookies export|import    # move logins to another computer
```

An exported cookies file is as good as your logins. Delete it once it is on the new computer.

## Connecting to Park Studio

| Data | Source of truth |
|---|---|
| Comments, DMs, leads | This app |
| Works, money received (posted receipts) | Park Studio |

This app pushes leads and a comment summary to Park Studio, and pulls back works and money received. It syncs after each lead change and every 10 minutes.

- **Same computer**: connects automatically and shares `~/.park-studio/chrome-profile`, so there is no second QR login.
- **Two computers**: on the Park Studio computer run `park-studio serve --host 0.0.0.0` and `park-studio link`, then enter its LAN address and the token here under Settings. The token travels over plain HTTP, so use it only on a network you trust.
- **Without Park Studio**: everything else works; you just get no attribution or money received.

"Expected" is an estimate from the follow-up stage. "Received" only comes from receipts posted in Park Studio.

## How Numbers and States Work

- The needs-reply count covers every record, not just the rows loaded on the page.
- One platform failing does not stop the others. The page names the platform, the reason, and when its data was last good.
- Edited replies are saved automatically and survive refreshes and syncs.
- When a platform gives no comment time, the time first seen is used.
- WeChat Channels syncs comments only; open its DM page for messages.

## Safety

- **Read-only collection**: never sends messages, never replies, never bypasses CAPTCHAs or logins.
- **Reply warnings**: drafts with WeChat IDs, phone numbers or external links are flagged. You decide whether to send.
- **This computer only**: there is no login, so other websites and other devices are refused. Behind a reverse proxy with its own login, allow it with `PARK_OPS_TRUSTED_HOSTS=your.domain`.
- **Local data**: the database and config live in `~/.park-ops/`. Passwords and tokens are never sent back to the page.
- **Shares Chrome politely**: waits while Park Studio is using the dedicated Chrome.

## Upgrading

On first start the app checks client records. Early versions imported history with wrong client IDs and could import clients twice. This is repaired automatically, after backing up the database to `~/.park-ops/ops.db.before-client-fix`.

## Development

```bash
pip install -e ".[dev]"
pytest
```

Each platform's scanner is one file in `src/park_ops/platforms/`. Tests never touch the real platforms, so scanners need a manual check while logged in. `security.py`, `chrome_lock.py` and `static/tokens.css` are the same files as in Park Studio; change both together.

## License

MIT
