# Park Studio OPS

> Local-first, open-source multi-platform operations cockpit for solo creators: **Comments & DMs → Platform-Native Local Groups → Daily AI Newsletter & Periodic Survey → WeChat Paid Ladder**.

The standalone sister repo to **[Park Studio](https://github.com/zinan92/park-studio)**, designed for a clean **two-machine solo-creator workflow**:
- **Machine 2 (Content)**: [`zinan92/park-studio`](https://github.com/zinan92/park-studio) — ideation, scripting, editing, covers, and publishing.
- **Machine 1 (OPS)**: **`zinan92/park-studio-ops`** — lightweight (no FFmpeg/Whisper), focused 100% on monitoring Xiaohongshu, Douyin, WeChat Channels, and X, growing native fan groups, and converting inbound demand.

## Zero Double QR-Code Scanning

When running on the same Mac as Park Studio, `park-studio-ops` automatically detects and shares `~/.park-studio/chrome-profile` (CDP port `:9333`) and imports existing comments/DMs from `~/.park-studio/studio.db` on first start.

## Quick Start

```bash
git clone https://github.com/zinan92/park-studio-ops.git
cd park-studio-ops
python3 -m pip install -e .
park-ops serve
```

Open `http://127.0.0.1:8792/` in your browser.

## Safety & Compliance

- Strictly **read-only** CDP collection — never auto-DMs strangers, never auto-posts replies, and never bypasses CAPTCHAs or auth gates.
- Built-in reply compliance guard flags off-platform contact words and defaults to platform-native local group scripts.

## License

MIT
