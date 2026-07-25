## Why

The persistent SSD prompt cache deliberately bypasses all speculative decoding because it cannot presently persist the complete per-slot speculative state. As a result, `--cache-ssd-dir` appears enabled with MTP but neither restores nor records entries, which is both confusing and leaves Qwen and Gemma MTP deployments without durable prompt reuse.

## What Changes

- Persist and restore the complete stable state needed by `draft-mtp` speculative decoding, including the MTP driver's per-sequence hidden-state handoff.
- Support both separate-KV MTP contexts used by Qwen3.5/3.6 dense and MoE models and shared-KV MTP contexts used by Gemma 4 Assistant models.
- Add an explicit SSD-cache capability decision after speculative initialization. When requested MTP configuration is unsupported, disable the SSD cache before it opens or mutates the cache directory and emit a clear startup warning.
- Version SSD snapshot payloads and compatibility metadata for speculative state and KV-sharing topology, preventing ordinary, separate-KV, and shared-KV entries from being mixed.
- Add coverage for MTP snapshot state round-trips, compatible restore, unsupported-MTP startup behavior, and Qwen/Gemma integration paths.

## Capabilities

### New Capabilities

- `mtp-ssd-prompt-cache`: Durable SSD prompt-cache support and explicit availability reporting for MTP speculative decoding.

### Modified Capabilities

- None.

## Impact

- Affects the server SSD cache module, server startup/cache coordination, and the common MTP speculative implementation.
- Changes only internal snapshot format and server diagnostics; no request API or public llama API changes are required.
- Requires model-backed integration coverage for Qwen MTP and Gemma 4 Assistant MTP configurations.
