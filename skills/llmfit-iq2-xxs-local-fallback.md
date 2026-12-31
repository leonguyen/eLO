# Skill: OpenCode auto-fallback with llmfit + Qwen2.5-Coder-1.5B IQ2_XXS

## When to use
- `opencode run ...` fails with free-token/quota/rate-limit/billing exhaustion (402/429, `insufficient_quota`, "out of free tokens", "quota exceeded").
- You need OpenCode to keep working offline on a CPU-only, low-core machine with a hardware-fit local coding model selected via [llmfit](https://github.com/AlexsJones/llmfit).
- You want a tiny (<600 MB) GGUF coding model that still drives OpenCode's tool/agent loop.

## What this integrates
- **llmfit** (`llmfit system`, `llmfit fit --json`) for hardware detection and model fit scoring.
- **Ollama** as the local OpenAI-compatible provider (`http://127.0.0.1:11434/v1`).
- **Qwen2.5-Coder-1.5B-Instruct.i1-IQ2_XXS.gguf** (511 MB, importance-matrix quantized) fetched with `llmfit download --quant IQ2_XXS` from `mradermacher/Qwen2.5-Coder-1.5B-Instruct-i1-GGUF` and registered via Ollama Modelfile as `qwen2.5-coder:1.5b-iq2_xxs`.
- `/usr/local/bin/opencode-llmfit-fallback`: hardware-fit selector/configurator that re-runs `llmfit fit --json --limit 3000`, ensures Ollama and the model are available, and updates `~/.config/opencode/opencode.json` + `~/.config/opencode/llmfit-fallback.env`.
- `/usr/local/bin/opencode` wrapper (real binary at `/usr/local/bin/opencode.real`): detects quota/token exhaustion on non-interactive `opencode run ...`, invokes the llmfit selector, and retries with `-m <selected local model>`.

## Hardware fit notes (example: 2 vCPU, 12.67 GB RAM, CPU-only, no GPU)
- `Qwen/Qwen3-Coder-30B-A3B-Instruct` — **Too Tight** (17.1 GB min RAM, 17.7 GB at Q4_K_M vs ~11 GB available).
- `prism-ml/Bonsai-1.7B-mlx-1bit` — fits RAM (~1.1 GB) but MLX format (Apple Silicon only), not runnable on x86 Linux.
- `microsoft/BitNet-b1.58-2B-4T`, `tiiuae/Falcon3-10B-Instruct-1.58bit`, `1bitLLM/bitnet_b1_58-large` (~0.7B) — packed 1.58-bit `safetensors` for `bitnet.cpp`; no GGUF/Ollama-compatible build, so they need a separate bitnet.cpp runtime.
- `Qwen2.5-Coder-1.5B-Instruct` IQ2_XXS — **Good fit**: 511 MB on disk, ~0.6 GB RAM, ~13.7 tok/s prefill on 2 cores, GGUF so it runs directly in Ollama/llama.cpp.

## Install / integrate
```bash
# 1. Prereqs (Linux container, no systemd)
command -v zstd >/dev/null || (apt-get update && apt-get install -y zstd)
command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1 || nohup ollama serve >/tmp/ollama-serve.log 2>&1 &

# 2. Download the IQ2_XXS GGUF selected by llmfit
llmfit system
llmfit download --quant IQ2_XXS "mradermacher/Qwen2.5-Coder-1.5B-Instruct-i1-GGUF"

# 3. Register it in Ollama with the Qwen2.5-Coder tool/chat template
ollama pull qwen2.5-coder:1.5b   # source of TEMPLATE/PARAMETERS
ollama show --modelfile qwen2.5-coder:1.5b \
  | sed 's|^FROM .*|FROM /root/.cache/llmfit/models/Qwen2.5-Coder-1.5B-Instruct.i1-IQ2_XXS.gguf|' \
  > /tmp/opencode/Modelfile.iq2_xxs
ollama create qwen2.5-coder:1.5b-iq2_xxs -f /tmp/opencode/Modelfile.iq2_xxs

# 4. Select + integrate the fallback (use --keep-default to keep free cloud as default)
/usr/local/bin/opencode-llmfit-fallback --keep-default
/usr/local/bin/opencode-llmfit-fallback --dry-run   # preview selection only
```

## Verify
```bash
llmfit --version
ollama list                 # shows qwen2.5-coder:1.5b-iq2_xxs (511 MB)
opencode models | grep qwen2.5-coder
opencode debug config       # model + providers.ollama + llmfit.fallback_model
cat ~/.config/opencode/llmfit-fallback.env
```

## Test local model
```bash
# Direct runtime
curl -s http://127.0.0.1:11434/api/generate \
  -d '{"model":"qwen2.5-coder:1.5b-iq2_xxs","prompt":"Reply with exactly: LOCAL_OK","stream":false,"options":{"num_predict":12,"temperature":0}}'

# Through OpenCode (allow ~2-3 min on 2 CPU cores for system-prompt prefill)
source ~/.config/opencode/llmfit-fallback.env
opencode run -m "$LLMFIT_FALLBACK_MODEL" "Reply with exactly: LOCAL_OK"
# expected: LOCAL_OK
```

## How auto-fallback behaves
- Wrapper path: `/usr/local/bin/opencode` (real binary preserved as `/usr/local/bin/opencode.real`).
- Triggers only for non-interactive `opencode run ...` when the output matches quota/token/rate-limit/billing patterns (402/429, `insufficient_quota`, `out of free tokens`, `quota exceeded`, `credit balance`, etc.).
- On exhaustion it runs `/usr/local/bin/opencode-llmfit-fallback`, which refreshes the llmfit hardware fit, updates `opencode.json` + `llmfit-fallback.env`, and then retries with `opencode.real -m <selected> ...`.
- If you pass `-m/--model` explicitly, the wrapper does not override it.
- Interactive TUI is passed through; select manually with:
  ```bash
  opencode -m ollama/qwen2.5-coder:1.5b-iq2_xxs
  ```

## Config
- `~/.config/opencode/opencode.json`: default `model` stays on free cloud (e.g. `opencode/big-pickle`), `providers.ollama.settings.baseURL = http://127.0.0.1:11434/v1`, and `llmfit.fallback_model = ollama/qwen2.5-coder:1.5b-iq2_xxs`.
- `~/.config/opencode/llmfit-fallback.env`: `LLMFIT_FALLBACK_MODEL`, `LLMFIT_FALLBACK_OLLAMA_TAG`, `LLMFIT_FALLBACK_BASE_URL`.
- Run `opencode-llmfit-fallback` without `--keep-default` to switch OpenCode's default model permanently to the local fallback.

## Troubleshooting
- `Ollama unreachable`: run `ollama serve`; check `curl http://127.0.0.1:11434/api/tags`.
- `Model unavailable: ollama/<tag>` after pulling/creating a new tag: run `opencode reload` (or `opencode models` to confirm discovery).
- Slow first token: OpenCode's system prompt is ~2k tokens; on 2 CPU cores prefill takes ~2-3 min. Keep other `llama-server` processes unloaded with `ollama stop <other-tag>`.
- Need a different tier: `opencode-llmfit-fallback --model qwen2.5-coder:1.5b` (Q4_K_M, 986 MB) or `--model qwen2.5-coder:7b` (4.7 GB, higher quality but ~2-3 tok/s on 2 cores).
