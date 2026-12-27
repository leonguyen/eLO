# Skill: OpenCode + llmfit local fallback

## When to use
- `opencode run ...` fails with token/quota/rate-limit/billing exhaustion (e.g. 402/429, "quota exceeded", "insufficient credits", "rate limit").
- You want OpenCode to keep working by retrying against a local model that fits the current machine.
- You need to select a hardware-appropriate local coding model.

## What this integrates
- **OpenCode** install (curl installer + `npm i -g @opencode/cli`).
- **llmfit** (AlexsJones/llmfit) to detect hardware and recommend a fitting model.
- **openset-llm** (https://github.com/opensetlabs/openset-llm) local OpenAI-compatible CPU runtime + ternary Bonsai coding model (tiers `27b`, `27b-2.5`, `9b`, `4b`, `2b`) selected by llmfit hardware fit.
- `/usr/local/bin/llmfit-openset-fallback`: hardware-fit selector that computes the RAM budget from `llmfit fit --json`, installs the matching openset-llm tier, starts `openset-llm serve --no-webui --ctx 16384` on `http://127.0.0.1:8090/v1`, and configures the `openset` provider + `openset/openset-llm` fallback in OpenCode. See [openset-llm-llmfit-fallback.md](./openset-llm-llmfit-fallback.md) for the full selector and wrapper source.
- An `opencode` wrapper that auto-retries **non-interactive** `opencode run ...` with the selected local model when quota/token errors are detected.
- OpenCode config fallback metadata (`~/.config/opencode/opencode.json` and `~/.config/opencode/llmfit-fallback.env`).

Source installer: `install.sh` (this repo) / upstream reference: https://github.com/AlexsJones/llmfit.

## Install / integrate
```bash
bash install.sh
# options:
#   --local            install llmfit to ~/.local/bin (no sudo)
#   --skip-opencode    skip OpenCode install
#   --skip-llmfit      skip llmfit install
#   --skip-ollama      skip ollama install/start/pull
#   --model <tag>      force Ollama model tag (e.g. qwen2.5-coder:7b)
#   --dry-run          show actions only
```

## Verify
```bash
opencode --version
llmfit --version
ollama --version
ollama list
llmfit recommend --json --use-case coding --limit 5
```

## Test local model (direct)
```bash
curl -fsS http://127.0.0.1:8090/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"openset-llm","messages":[{"role":"user","content":"Reply with exactly: LOCAL_OK"}],"max_tokens":16,"stream":false}'
```

## Test OpenCode with local model
```bash
opencode run --agent local-fallback -m openset/openset-llm "Reply with exactly: LOCAL_OK"
OPENCODE_FALLBACK_TEST=1 opencode run "Reply with exactly: LOCAL_OK"   # simulated exhaustion -> auto-fallback
```

## How fallback behaves
- Wrapper path: `opencode` (real binary preserved as `opencode.real`).
- Triggers only for `opencode run ...` (non-interactive/automatable).
- Detects exhaustion heuristically from output (quota/rate-limit/billing/402/429/token-limit signals).
- Retries as: `opencode -m <LLMFIT_FALLBACK_MODEL> run ...`.
- If user passes `-m/--model`, wrapper does **not** override.
- Interactive TUI is passed through (no auto-override); choose model manually:
  ```bash
  opencode -m ollama/qwen2.5-coder:1.5b
  ```

## Config
- `~/.config/opencode/opencode.json` — `providers.openset` (baseURL `http://127.0.0.1:8090/v1`, package `@opencode/ai/providers/openai-compatible`), free cloud default model, and `llmfit` fallback metadata.
- `~/.config/opencode/llmfit-fallback.env` — `LLMFIT_FALLBACK_MODEL`, `LLMFIT_FALLBACK_OPENSET_MODEL`, `LLMFIT_FALLBACK_BASE_URL`.
- Re-run `llmfit-openset-fallback` any time to re-evaluate hardware fit and refresh the selection.

## Troubleshooting
- `npm error Error: EACCES: permission denied, mkdir '/usr/local/lib/node_modules/@opencode'`:
  - `install.sh` now auto-selects a user-writable npm global prefix (`~/.npm-global`) and exports `npm_config_prefix` before installing, so non-root installs avoid `/usr/local` permissions.
  - Add the bin dir to your shell profile and start a new shell:
    ```bash
    echo 'export PATH="$HOME/.npm-global/bin:$PATH"' >> ~/.bashrc
    export PATH="$HOME/.npm-global/bin:$PATH"
    ```
  - Re-run `bash install.sh` (or install directly: `npm install -g --prefix "$HOME/.npm-global" @opencode/cli`).
- `ollama` not responding: `ollama serve` (or start service) then `curl http://127.0.0.1:11434/api/tags`.
- Model too large / slow: pick a smaller tag from `llmfit recommend --use-case coding` and rerun `install.sh --model <tag>`.
- Check real binary/wrapper: `which -a opencode && head -5 $(which opencode)`.
