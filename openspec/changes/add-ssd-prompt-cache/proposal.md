## Why

llama-server's prompt cache is host-memory only and its reusable state is lost when a slot is replaced, RAM cache entries are evicted, or the server restarts. Long-running conversations can therefore require expensive re-prefills even when their earlier context is still valuable.

An optional, bounded SSD-backed cache provides durable reuse across slot churn and restarts without requiring users to manage named conversations, cache tiers, or individual cache entries.

## What Changes

- Add an optional SSD-backed prompt-cache layer for llama-server, configured by a cache directory, a maximum cache size in MiB, and `--cache-ssd-prefix-advantage`, used for both snapshot spacing and SSD-versus-RAM selection.
- Persist complete, compatible sequence-state snapshots that can be restored after a server restart.
- Offer every stable post-decode slot state to the SSD cache independently of the existing active-slot and RAM prompt caches, while persisting only prefixes that advance by the configured minimum advantage.
- Identify reusable snapshots by a model/configuration key, token-prefix length, and a cryptographic 128-bit prefix digest; restore only exact matching prefixes.
- Represent snapshot ancestry with immutable parent links so cache policy can reason about branches without user-provided conversation IDs.
- Deduplicate identical snapshot prefixes across slots and lineages.
- Select between active-slot, RAM-cache, and SSD-cache candidates with a fixed, configurable minimum additional reusable-prefix threshold before disk is preferred over RAM; only restore the selected source.
- Admit and evict SSD entries with an aging, size-aware, frequency-aware policy whose per-hit value is the marginal work saved relative to the nearest retained ancestor snapshot.
- Capture one admitted snapshot into a bounded private RAM staging buffer, then commit it through one asynchronous mapped-file worker. Use crash-safe writes and startup recovery for the cache directory. Incomplete, corrupt, or incompatible entries are ignored as cache misses.
- Scope initial SSD caching to text-only prompt states. Existing multimodal and RAM-cache behavior remains unchanged.
- Keep the feature encapsulated in dedicated server cache modules with narrow integration points rather than spreading SSD storage and policy through llama-server or llama core.

## Capabilities

### New Capabilities

- `ssd-prompt-cache`: Durable, capacity-bounded prompt-state caching for llama-server, including snapshot lookup, persistence, source selection, and adaptive admission/eviction.

### Modified Capabilities

- None.

## Impact

- Affected server code: argument parsing and documentation, narrow server context/slot lifecycle hooks, prompt-cache lookup selection, server metrics, and dedicated SSD cache storage components.
- Adds filesystem I/O in the configured cache directory, with owner-only permissions and single llama-server ownership of that directory.
- Adds no request API parameters and does not change behavior unless the SSD cache is configured.
- Reuses llama sequence-state serialization APIs and must validate compatibility with the loaded model, KV/context configuration, and adapter stack before restoring a state.
