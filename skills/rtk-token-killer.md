# RTK (Rust Token Killer) integration for eLO / OpenCode

Use this skill when you want to reduce LLM token usage from noisy shell command output (git, tests, logs, builds) while working in eLO or with OpenCode.

## What RTK does
- Proxies common CLI commands and compresses output before it reaches the agent/context.
- Typical wins: `git status/diff/log`, test runs, build/lint output, file listings.
- Tracks local savings with `rtk gain`.

Project: https://github.com/rtk-ai/rtk

## Install (local)
```bash
curl -fsSL https://raw.githubusercontent.com/rtk-ai/rtk/refs/heads/master/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
rtk --version
rtk gain
```

## Wire into OpenCode
```bash
rtk init -g --opencode
# or
rtk init -g --agent opencode
```
Restart OpenCode after wiring.

## Verify
```bash
rtk --version
rtk gain
rtk discover --all --since 7   # optional: find missed savings opportunities
```

## How it behaves in eLO
- eLO terminal runs commands inside the container/shell; RTK can be installed in that same environment.
- For Docker images, add the RTK install step in the image build (or run the installer at startup for dev images) and ensure `~/.local/bin` is on `PATH`.
- RTK is transparent: agents keep running normal commands; the hook rewrites to `rtk <cmd>` where supported.

## Notes / safety
- RTK changes *output shown to the agent*, not the underlying command semantics.
- If a command looks mis-summarized, rerun with the original command directly (bypassing RTK) to inspect full output.
- Telemetry/behavior follows RTK's own docs; check `rtk --help` and the upstream README.
