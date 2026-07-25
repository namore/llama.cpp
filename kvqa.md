# Technical Report: `--cache-ram` Parameter in llama-server

## Overview

The `--cache-ram N` parameter sets the maximum cache size in MiB for llama-server's **prompt cache**, which stores both K/V cache state and context checkpoints.

---

## What Does `--cache-ram` Affect?

### Both K/V Cache AND Context Checkpoints

The prompt cache stores **both** components together:

1. **K/V Cache State** (primary):
   - Captured via `llama_state_seq_get_data_ext()` in `server-context.cpp:238-241`
   - Stores the full K/V cache memory for target and draft contexts
   - Enables skipping prompt re-processing on cache hits

2. **Context Checkpoints** (included when present):
   - Stored nested inside cached prompts in `server-task.h:601`
   - Size calculation includes checkpoints: `state_size_tgt + state_size_dft + checkpoints_size` (`server-task.cpp:1672`)
   - Checkpoints are copied along with prompt data (`server-task.cpp:1729`)

**Key Relationship:** Checkpoints are **nested inside** cached prompts. A cached prompt can contain multiple checkpoints, and both contribute to the total cache size.

---

## What Happens When Limits Are Exceeded?

### 1. `--context-checkpoints` Exceeded (Count Limit)

| Aspect | Behavior |
|--------|----------|
| **Location** | `server-context.cpp:2293-2300` |
| **Mechanism** | LRU eviction of oldest checkpoint within that slot |
| **Scope** | Per-slot only; independent for each concurrent request |
| **Result** | Strict enforcement of checkpoint count limit |

### 2. `--cache-ram` Exceeded (Size Limit)

| Situation | Behavior |
|-----------|----------|
| **Single entry > cache limit** | Prompt + checkpoints skipped entirely; not cached (`server-task.cpp:1675-1678`) |
| **Cache full, entry fits after eviction** | Oldest cached prompts evicted via LRU until room exists (`server-task.cpp:1694-1701`) |

**Key Points:**
- Checkpoints are **bundled** with their parent prompt; cannot be cached separately
- `--cache-ram` enforces a **global size limit** across all cached prompts
- Eviction removes entire prompt entries (including all their checkpoints)

---

## Configuration Parameters

| Parameter | Purpose | Scope |
|-----------|---------|-------|
| `--cache-ram N` | Max cache size in MiB | Global (all slots) |
| `--context-checkpoints N` | Max checkpoints per slot | Per-slot |

---

## Summary

`--cache-ram` controls a unified cache storing **both K/V state and context checkpoints**. The two limits operate independently: checkpoint count is enforced per-slot with local LRU eviction, while cache size is enforced globally with LRU eviction of entire prompt entries.
