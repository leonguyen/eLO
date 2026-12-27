# Skill: Auto-fallback OpenCode to a hardware-fit openset-llm local model (llmfit)

## When to use
- OpenCode free/cloud tokens, quota, rate limit, or billing are exhausted (`402`, `429`, `insufficient_quota`, `out of free tokens`, `quota exceeded`).
- You want OpenCode to keep working automatically with a local model that actually fits the current CPU/RAM, without per-token fees.
- You want to run `openset-llm` (https://github.com/opensetlabs/openset-llm) as an OpenAI-compatible fallback and select its model size with `llmfit` (https://github.com/AlexsJones/llmfit).

## What this integrates
- **llmfit** (`AlexsJones/llmfit`): inspects CPU/RAM/GPU and returns machine-readable fit data (`llmfit fit --json`, `llmfit recommend --json --use-case coding`).
- **openset-llm** (`opensetlabs/openset-llm`): fast CPU-only ternary Bonsai models served on `127.0.0.1:<port>/v1` (OpenAI-compatible). Tiers: `27b` (8 GB RAM), `27b-2.5` (8 GB), `9b` (4 GB), `4b` (4 GB), `2b` (2 GB).
- **`/usr/local/bin/llmfit-openset-fallback`**: reads llmfit's available RAM and top coding fit, chooses a tier that fits (prefill speed matters on 2-vCPU AVX2 boxes, so <=3 cores gets `2b`, 4–7 cores `9b`, >=8 cores `27b`), installs the model, starts/restarts the server, and writes the OpenCode provider + fallback config.
- **`/usr/local/bin/opencode` wrapper**: preserves the real binary as `opencode.real`; on `opencode run ...` failure it detects token/quota/billing exhaustion, runs the selector, and retries with `-m openset/openset-llm --agent local-fallback`.
- **`~/.config/opencode/agents/local-fallback.md`**: minimal-prompt, no-tool agent. The default `build` agent sends ~8k tokens of tool schemas; on a 2-core AVX2 CPU that takes ~10 minutes just for prefill with `2b` (~50 minutes with `9b`). With the minimal agent the prompt is ~620 tokens and replies land in ~45–60 s.

## 1) Install llmfit and openset-llm
```bash
# llmfit (https://github.com/AlexsJones/llmfit)
command -v llmfit >/dev/null || curl -fsSL https://llmfit.axjns.dev/install.sh | sh
llmfit system
llmfit fit --json --limit 400 | python3 -c '
import json,sys
d=json.load(sys.stdin); ms=d["models"] if isinstance(d,dict) else d
print("available_ram_gb", ms[0].get("memory_available_gb"))
c=[m for m in ms if m.get("runnable") and "code" in ((m.get("use_case") or "")+(m.get("name") or "")).lower()]
b=max(c,key=lambda m:m.get("score") or 0); print("top_coding_fit", b["name"], b["memory_required_gb"])
'

# openset-llm prebuilt engine + a small model to start (the selector may pick another tier)
curl -fsSL https://raw.githubusercontent.com/opensetlabs/openset-llm/main/get.sh | OPENSET_LLM_MODEL=2b bash
~/.local/bin/openset-llm check
```

## 2) Selector: `/usr/local/bin/llmfit-openset-fallback`
Install this file and `chmod +x` it. Defaults to port `8090` (port `8080` is often occupied by other services; override with `OPENSET_LLM_PORT` / `OPENSET_LLM_BASE_URL`, and override the tier with `OPENSET_LLM_MODEL`).

```bash
#!/usr/bin/env bash
# Select a hardware-fitting local coding model with llmfit
# (https://github.com/AlexsJones/llmfit), serve it with openset-llm
# (https://github.com/opensetlabs/openset-llm), and wire it into OpenCode as
# the automatic fallback for exhausted free/cloud tokens.
set -euo pipefail

HOME_DIR="${HOME:-/root}"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME_DIR/.config}/opencode"
CONFIG_JSON="$CONFIG_DIR/opencode.json"
FALLBACK_ENV="$CONFIG_DIR/llmfit-fallback.env"
OPENSET_HOME="${OPENSET_LLM_HOME:-$HOME_DIR/.openset-llm}"
OPENSET_BIN="${OPENSET_LLM_BIN:-$HOME_DIR/.local/bin/openset-llm}"
PORT="${OPENSET_LLM_PORT:-8090}"
BASE_URL="${OPENSET_LLM_BASE_URL:-http://127.0.0.1:$PORT/v1}"
LOG_FILE="${OPENSET_LLM_LOG:-/tmp/opencode/openset-serve.log}"
FALLBACK_MODEL="openset/openset-llm"
QUIET="${LLMFIT_OPENSET_QUIET:-0}"

say() { [ "$QUIET" = "1" ] || printf '[llmfit-openset] %s\n' "$*" >&2; }
die() { printf '[llmfit-openset] error: %s\n' "$*" >&2; exit 1; }

command -v llmfit >/dev/null 2>&1 || die "llmfit not found (https://github.com/AlexsJones/llmfit)"
command -v python3 >/dev/null 2>&1 || die "python3 is required"

# 1) Hardware fit via llmfit: available RAM + best runnable coding model's footprint.
read -r AVAIL_GB TOP_CODING_GB TOP_CODING_NAME < <(
  llmfit fit --json --limit 400 | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception as e:
    print("0 0 unknown", file=sys.stderr); sys.exit(1)
models = d.get("models", d) if isinstance(d, dict) else d
models = models if isinstance(models, list) else []
avail = 0.0
for m in models:
    if m.get("memory_available_gb"):
        avail = float(m["memory_available_gb"]); break
coders = [m for m in models if m.get("runnable") and "code" in ((m.get("use_case") or "") + " " + (m.get("name") or "")).lower()]
if coders:
    best = max(coders, key=lambda m: float(m.get("score") or 0))
    mem = float(best.get("memory_required_gb") or 0)
    name = best.get("name") or "unknown"
else:
    mem, name = 0.0, "unknown"
print(f"{avail:.2f} {mem:.2f} {name}")
'
) || die "llmfit fit --json failed"

[ "${AVAIL_GB:-0}" != "0" ] || die "could not read available RAM from llmfit"
CORES="$(nproc 2>/dev/null || echo 2)"
# Keep ~1 GB headroom for the agent process/OS; cap by llmfit's top coding fit.
BUDGET_GB="$(python3 -c "print(f'{min(max(0.0, $AVAIL_GB - 1.0), max(0.0, $TOP_CODING_GB)):.2f}')")"

# 2) Map hardware fit to an openset-llm Bonsai model tier.
# 27b needs 8 GB RAM; 9b/4b need 4 GB; 2b needs 2 GB.
# Prefill speed on 2 vCPU / AVX2-only boxes is the bottleneck for agent prompts,
# so low-core machines get the fast 2b tier, 4-7 cores get 9b, >=8 cores get 27b.
if [ "${CORES:-2}" -ge 8 ] && python3 -c "exit(0 if $BUDGET_GB >= 8.0 else 1)"; then
  TIER="27b"
elif [ "${CORES:-2}" -ge 4 ] && python3 -c "exit(0 if $BUDGET_GB >= 4.0 else 1)"; then
  TIER="9b"
elif python3 -c "exit(0 if $BUDGET_GB >= 2.0 else 1)"; then
  TIER="2b"
else
  die "no openset-llm model fits available RAM (${AVAIL_GB} GB, budget ${BUDGET_GB} GB)"
fi
TIER="${OPENSET_LLM_MODEL:-$TIER}"
case "$TIER" in
  27b|27b-2.5|9b|4b|2b) ;;
  *) die "unsupported openset-llm model id: $TIER" ;;
esac
say "llmfit: ${AVAIL_GB} GB RAM available, ${CORES} CPU cores; top coding fit ${TOP_CODING_NAME} (${TOP_CODING_GB} GB) -> openset-llm ${TIER}"

# 3) Install openset-llm and the selected model if needed.
if [ ! -x "$OPENSET_BIN" ]; then
  say "installing openset-llm (${TIER}) from https://github.com/opensetlabs/openset-llm"
  curl -fsSL https://raw.githubusercontent.com/opensetlabs/openset-llm/main/get.sh \
    | OPENSET_LLM_MODEL="$TIER" bash
fi
[ -x "$OPENSET_BIN" ] || die "openset-llm command not found at $OPENSET_BIN"

CURRENT_TIER="$(cat "$OPENSET_HOME/models/default" 2>/dev/null || echo 27b)"
if [ "$CURRENT_TIER" != "$TIER" ]; then
  say "preparing openset-llm model ${TIER}"
  "$OPENSET_BIN" install --model "$TIER"
fi

# 4) Start (or restart on tier change) the OpenAI-compatible local server.
TIER_FILE="$CONFIG_DIR/openset-serve-tier"
SERVING_TIER="$(cat "$TIER_FILE" 2>/dev/null || true)"
if [ "$SERVING_TIER" != "$TIER" ]; then
  # Stop a running server from a previous tier on this port without touching other services.
  OLD_PIDS="$(ss -ltnp 2>/dev/null | awk -v p=":$PORT" '$4 ~ (p "$") { match($0, /pid=[0-9]+/); if (RSTART) print substr($0, RSTART+4, RLENGTH-4) }' || true)"
  for pid in $OLD_PIDS; do
    if tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null | grep -q "llama-server"; then
      say "stopping previous openset-llm server (pid $pid)"
      kill "$pid" 2>/dev/null || true
    fi
  done
  sleep 2
  say "starting openset-llm $TIER server at $BASE_URL"
  mkdir -p "$(dirname "$LOG_FILE")" "$CONFIG_DIR"
  OPENSET_LLM_MODEL="$TIER" nohup "$OPENSET_BIN" serve --no-webui --ctx 16384 --port "$PORT" >"$LOG_FILE" 2>&1 &
  disown || true
  READY=0
  for _ in $(seq 1 180); do
    if curl -fsS --max-time 2 "$BASE_URL/models" >/dev/null 2>&1; then
      READY=1
      break
    fi
    sleep 1
  done
  [ "$READY" = "1" ] || die "openset-llm server did not become ready; see $LOG_FILE"
  printf '%s\n' "$TIER" > "$TIER_FILE"
fi
say "local server ready: $BASE_URL (openset-llm $TIER)"

# 5) Wire the openset provider + fallback into OpenCode config.
mkdir -p "$CONFIG_DIR"
python3 - "$CONFIG_JSON" "$BASE_URL" "$TIER" "$AVAIL_GB" "$TOP_CODING_NAME" <<'PY'
import json, os, sys
path, base_url, tier, avail, top = sys.argv[1:6]
cfg = {}
if os.path.exists(path):
    try:
        with open(path) as f:
            cfg = json.load(f)
    except Exception:
        cfg = {}
providers = cfg.get("providers") or {}
providers["openset"] = {
    "name": "openset-llm (local fallback)",
    "package": "@opencode/ai/providers/openai-compatible",
    "settings": {"baseURL": base_url, "apiKey": "unused"},
    "models": {"openset-llm": {"name": f"openset-llm ({tier})"}},
}
# Remove the stale/unavailable ollama fallback provider if present.
providers.pop("ollama", None)
cfg["providers"] = providers
# Keep a working free cloud model as the default; the wrapper switches to
# openset/openset-llm only when free/cloud tokens are exhausted.
if not str(cfg.get("model", "")).startswith("opencode/"):
    cfg["model"] = "opencode/deepseek-v4.1-flash-free"
cfg["llmfit"] = {
    "fallback_model": "openset/openset-llm",
    "fallback_provider": "openset",
    "fallback_runtime": "openset-llm (https://github.com/opensetlabs/openset-llm)",
    "fallback_open_set_model": tier,
    "selected_by": f"llmfit fit --json / recommend --use-case coding ({avail} GB RAM, top coding fit {top})",
    "model_set_by_llmfit": True,
}
with open(path, "w") as f:
    json.dump(cfg, f, indent=2)
    f.write("\n")
PY

cat > "$FALLBACK_ENV" <<EOF
# Auto-selected by llmfit (https://github.com/AlexsJones/llmfit) for OpenCode fallback
LLMFIT_FALLBACK_MODEL=$FALLBACK_MODEL
LLMFIT_FALLBACK_PROVIDER=openset
LLMFIT_FALLBACK_OPENSET_MODEL=$TIER
LLMFIT_FALLBACK_BASE_URL=$BASE_URL
LLMFIT_SELECTED_BY="llmfit fit --json (coding-capable, ${AVAIL_GB} GB RAM)"
EOF

say "configured OpenCode fallback: $FALLBACK_MODEL (openset-llm $TIER)"
```

## 3) Minimal local agent: `~/.config/opencode/agents/local-fallback.md`
```markdown
---
description: Minimal-prompt local fallback agent used when cloud/free tokens are exhausted
mode: primary
model: openset/openset-llm
permissions:
  - action: "*"
    resource: "*"
    effect: deny
---
You are a concise assistant running locally on a CPU-only machine. Reply briefly and directly.
```

## 4) Wrapper: `/usr/local/bin/opencode`
Keep the real binary at `/usr/local/bin/opencode.real` and replace `opencode` with:

```bash
#!/usr/bin/env bash
# OpenCode wrapper: auto-fallback to a local llmfit-selected openset-llm model
# when OpenCode fails due to token/quota/rate-limit/auth-billing exhaustion.
set -euo pipefail

SELF="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
REAL_OPENCODE=""
for c in "$(dirname "$0")/opencode.real" "$HOME/.local/bin/opencode.real" "/usr/local/bin/opencode.real" "$HOME/.npm-global/bin/opencode" "$HOME/.opencode/bin/opencode" "/tools/node/bin/opencode"; do
  if [ -x "$c" ]; then
    if [ "$c" -ef "$0" ] 2>/dev/null; then continue; fi
    REAL_OPENCODE="$c"
    break
  fi
done
if [ -z "$REAL_OPENCODE" ]; then
  while IFS= read -r c; do
    [ -x "$c" ] || continue
    if [ "$c" -ef "$0" ] 2>/dev/null; then continue; fi
    REAL_OPENCODE="$c"
    break
  done < <(which -a opencode 2>/dev/null || true)
fi
[ -n "$REAL_OPENCODE" ] || { echo "opencode.real not found (wrapper: $SELF)" >&2; exit 127; }

FALLBACK_ENV="${XDG_CONFIG_HOME:-$HOME/.config}/opencode/llmfit-fallback.env"
if [ -f "$FALLBACK_ENV" ]; then
  # shellcheck disable=SC1090
  . "$FALLBACK_ENV"
fi
FALLBACK_MODEL="${OPENCODE_FALLBACK_MODEL:-${LLMFIT_FALLBACK_MODEL:-}}"

# No fallback configured -> passthrough.
if [ -z "$FALLBACK_MODEL" ]; then
  exec "$REAL_OPENCODE" "$@"
fi

# User explicitly chose a model -> respect it.
for a in "$@"; do
  case "$a" in
    --model|-m|--model=*) exec "$REAL_OPENCODE" "$@" ;;
  esac
done

# Auto-fallback only for `run` (non-interactive / automatable) where we can
# detect failure and safely retry. Interactive TUI is passed through.
is_run=""
for a in "$@"; do
  if [ "$a" = "run" ]; then is_run="1"; break; fi
done
if [ -z "$is_run" ]; then
  exec "$REAL_OPENCODE" "$@"
fi

LOG="$(mktemp -t opencode-run.XXXXXX.log 2>/dev/null || echo "/tmp/opencode-run.$$.log")"
cleanup() { rm -f "$LOG"; }
trap cleanup EXIT

set +e
if [ "${OPENCODE_FALLBACK_TEST:-0}" = "1" ]; then
  # Deterministic simulation of cloud free-token exhaustion for verifying auto-fallback.
  printf 'error: insufficient_quota: out of free tokens (simulated)\n' | tee "$LOG" >&2
  status=1
else
  "$REAL_OPENCODE" "$@" 2>&1 | tee "$LOG"
  status=${PIPESTATUS[0]}
fi
set -e

if [ "$status" -eq 0 ]; then
  exit 0
fi

# Detect token/quota/rate-limit/billing exhaustion heuristically.
if grep -Eqi "out of token|insufficient.?quota|quota exceeded|rate.?limit|too many requests|billing|credit balance|insufficient.?credit|payment required|status.?code.?429|status.?code.?402|\\b429\\b|\\b402\\b|exceeded.*(quota|limit|budget|token)|token limit|context length exceeded" "$LOG"; then
  echo "" >&2
  echo "[llmfit-fallback] OpenCode failed due to token/quota/rate-limit exhaustion." >&2
  echo "[llmfit-fallback] Selecting a hardware-fit local openset-llm model via llmfit..." >&2
  if [ -x /usr/local/bin/llmfit-openset-fallback ]; then
    /usr/local/bin/llmfit-openset-fallback >&2 || { echo "[llmfit-fallback] local setup failed." >&2; exit "$status"; }
    # shellcheck disable=SC1090
    . "$FALLBACK_ENV"
    FALLBACK_MODEL="${OPENCODE_FALLBACK_MODEL:-${LLMFIT_FALLBACK_MODEL:-$FALLBACK_MODEL}}"
  fi
  echo "[llmfit-fallback] Retrying with local hardware-fit model: $FALLBACK_MODEL" >&2
  echo "[llmfit-fallback] (model selected by llmfit: https://github.com/AlexsJones/llmfit, runtime: https://github.com/opensetlabs/openset-llm)" >&2
  # Use the minimal-prompt local agent unless the user chose one explicitly;
  # the default build agent's tool schemas are ~8k tokens, too slow on 2 CPUs.
  HAS_AGENT=""
  for a in "$@"; do
    case "$a" in --agent|-a|--agent=*) HAS_AGENT="1"; break ;; esac
  done
  # Subcommand ("run") must come before flags in OpenCode v2.
  SUBCMD="${1:-run}"
  shift || true
  if [ -z "$HAS_AGENT" ]; then
    exec "$REAL_OPENCODE" "$SUBCMD" --agent local-fallback -m "$FALLBACK_MODEL" "$@"
  fi
  exec "$REAL_OPENCODE" "$SUBCMD" -m "$FALLBACK_MODEL" "$@"
fi

exit "$status"
```

## 5) Config written by the selector
- `~/.config/opencode/opencode.json`: `providers.openset` with `package: "@opencode/ai/providers/openai-compatible"`, `settings.baseURL: "http://127.0.0.1:8090/v1"`, `settings.apiKey: "unused"`, model `openset-llm`; default `model` stays on a free `opencode/...` model; `llmfit` metadata records the selected tier.
- `~/.config/opencode/llmfit-fallback.env`: `LLMFIT_FALLBACK_MODEL=openset/openset-llm`, `LLMFIT_FALLBACK_OPENSET_MODEL`, `LLMFIT_FALLBACK_BASE_URL`.
- `~/.config/opencode/openset-serve-tier`: tier currently served, so the selector restarts the server when hardware fit changes.

## 6) Verify & test local model
```bash
# Selector (idempotent; refreshes hardware fit)
llmfit-openset-fallback

# Direct OpenAI-compatible API
curl -fsS http://127.0.0.1:8090/v1/models
curl -fsS http://127.0.0.1:8090/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"openset-llm","messages":[{"role":"user","content":"Reply with exactly: LOCAL_OK"}],"max_tokens":16,"stream":false}'

# Through OpenCode with the local model
opencode run --agent local-fallback -m openset/openset-llm "Reply with exactly: LOCAL_OK"
# Expected output: LOCAL_OK

# End-to-end test of automatic quota-exhaustion fallback (no cloud quota spent)
OPENCODE_FALLBACK_TEST=1 opencode run "Reply with exactly: LOCAL_OK"
# Expected: exhaustion detected -> llmfit tier selected -> LOCAL_OK from openset/openset-llm

opencode debug config | grep -A6 '"openset"'
```

## Notes / caveats
- Choose a free port that is not already bound (`ss -ltnp`); `8080` is commonly taken by other services. The selector defaults to `8090`.
- On CPU-only AVX2 boxes (no AVX-512 VNNI), prompt prefill is the bottleneck: ~13 tok/s for `2b` and ~2.7 tok/s for `9b` on 2 vCPU. Use `--agent local-fallback` (minimal prompt, no tools) for responsive local replies, or manually switch to `--agent build` if you accept multi-minute turns for tool-using work.
- Re-run `llmfit-openset-fallback` after hardware, RAM, or model-catalog changes; it also restarts the server if the fit picks a different tier.
- `openset-llm` server has no authentication; keep it bound to `127.0.0.1`.
