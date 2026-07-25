## Context

llama-server keeps active sequence state in slot KV memory and can transfer serialized prompt states through a bounded host-memory prompt cache. Neither cache persists across a server restart. The RAM prompt cache is also populated only by particular slot replacement paths, so it does not provide a universal snapshot lifecycle for long-lived active slots.

The new cache is an optional, single-process, text-only persistence layer. It must preserve correct state reuse across restarts without requiring the caller to name conversations or manage cache entries. A snapshot can be very large, so cache writes, reads, and eviction decisions must consider both bytes and avoided prompt work.

## Goals / Non-Goals

**Goals:**

- Provide durable, exact-prefix prompt-state reuse across slot churn and restarts.
- Use only a cache directory and a maximum MiB limit as user-facing SSD-cache configuration.
- Use a fixed, configurable minimum SSD prefix advantage to decide when disk should beat a shorter volatile candidate.
- Capture every stable decoded slot state through one integration point, independently of RAM-cache admission.
- Select the best active, RAM, or SSD state without loading an SSD payload until it wins selection.
- Retain snapshots according to observed usefulness, marginal recomputation avoided, and byte cost.
- Recover safely from interrupted writes, corrupt files, and incompatible state.

**Non-Goals:**

- User-visible conversations, cache tiers, cache-entry APIs, or manual cache classification.
- Shared ownership of a cache directory by multiple llama-server processes.
- Cross-model reuse, multimodal prompt caching, or cache encryption.
- Persisting arbitrary partial rollback checkpoints for the first version.
- Guaranteeing retention of every newly captured state.
- Broad changes to the public llama API, core model execution, or unrelated server cache behavior.

## Decisions

### Independent SSD snapshot service

Introduce one SSD snapshot service with two public operations after configuration:

- `lookup`: return the best matching, lightweight restorable snapshot handle, or no result. It consults metadata only and does not read the state payload.
- `enter`: receive a stable slot state after decoding. It owns duplicate detection, candidate eligibility, lineage bookkeeping, admission, serialization, persistence, and eviction; it may decide not to write anything.

The server remains responsible for comparing candidates from the active slot, RAM prompt cache, and the SSD `lookup` handle. It chooses the greatest estimated net benefit and restores only the winner. This keeps storage lifecycles independent while avoiding unnecessary SSD reads.

The feature is encapsulated in dedicated server-side SSD cache files. Storage, metadata, hashing, lineage, admission, eviction, and recovery remain private to that service. Existing code changes are limited to configuration, service lifetime ownership, one post-decode `enter` call, one lookup coordination point, and diagnostics. The design uses existing sequence-state APIs and does not require a public llama API or model-execution change.

Alternatives considered:

- Make the SSD cache a spill target only for RAM-cache eviction. This misses active long-lived slots and couples durability to RAM capacity.
- Let SSD lookup restore immediately. This makes it impossible to compare a disk state with a cheaper RAM or active-slot candidate.

### Single stable candidate hook

Call `enter` once at the end of each successful `post_decode` pass, after speculative acceptance or rollback has settled. At that point the KV state is complete for the evaluated `slot.prompt` prefix. The newly sampled token is deliberately not included until it is evaluated in a later decode pass.

For a new candidate with prefix length `n`, `enter` finds the deepest compatible, exact-prefix SSD ancestor that is retained or in flight. Let its prefix length be `n_prev`, or zero when there is no such ancestor. `enter` rejects the candidate before state-size lookup or payload capture unless:

```text
n >= n_prev + N
```

`N` is the configured SSD prefix-advantage, which defaults to the configured server batch size. This makes the same simple token distance the snapshot interval and the minimum advantage required for SSD to displace a volatile state. A candidate that passes the interval guard can still be rejected by duplicate detection, capacity reservation, or admission policy.

The service therefore performs a cheap metadata-only rejection on most calls. It only obtains the serialized state size and captures payload bytes when the prefix is new, advances sufficiently beyond its durable fallback, and can plausibly be admitted. This single hook covers prompt processing, active generation, and states that will later become idle, without depending on the RAM-cache path.

### Exact prefix identity and immutable ancestry

Each snapshot records:

- an immutable snapshot ID and parent snapshot ID;
- the evaluated prefix token count;
- a cryptographic 128-bit digest of the complete token prefix, domain-separated and including the token count;
- a compatibility key;
- immutable payload descriptors and integrity checks.

The parent link is used only by retention policy. A snapshot is reusable only when the new request has at least its token count and the digest of that exact request prefix matches. No token history or token suffix is persisted. The cache deduplicates snapshots with the same compatibility key, prefix length, and prefix digest.

This accepts the negligible collision probability of a cryptographic 128-bit digest in exchange for removing duplicated prompt token storage. The cache does not use a hash-only partial-prefix match.

### Strict-prefix restore and first-version model scope

An SSD snapshot is restored only as a complete prefix of the incoming request. The server does not load a longer SSD state and trim it to a shorter LCP. This avoids needing to persist `common_prompt_checkpoint` rollback states for SWA, recurrent, and hybrid models.

Because the server must evaluate one final input token to obtain logits, an exactly identical request may use the preceding SSD snapshot rather than trim the tip state. The maximum recomputation is one snapshot interval. A later change may introduce a dedicated pre-final-token state if measurements show this fallback is too costly.

The first version caches only text-only prompts. Multimodal `server_tokens` use media chunk identities and positional geometry that are not represented by token IDs alone. Existing RAM-cache behavior remains available for those requests.

### Compatibility and snapshot contents

Each state payload contains the complete target sequence state, plus independent draft and speculative state where the current server configuration requires them. It includes a compact compatibility record covering:

- a cheap local model-file identity derived from canonical split-file identities, sizes, timestamps, and relevant model metadata;
- state-layout and cache-format compatibility versions, not the llama.cpp build commit as a hard gate;
- context/KV settings that change sequence-state interpretation;
- a fixed-size adapter-stack fingerprint containing ordered adapter identities, scales, and aLoRA state.

The build commit is diagnostic metadata only. A failed restore is treated as a cache miss and the invalid entry becomes eligible for cleanup. This permits reuse across unrelated llama-server updates while rejecting known incompatible data without hashing model weights at startup.

### Persistence, capture, and recovery

For an admitted active-slot candidate, create a sized temporary file and capture the sequence state directly into a writable mapped payload. This avoids a second multi-GiB host vector. After capture, a bounded background commit path verifies integrity, syncs the file, atomically renames it, and publishes its metadata. The capture itself remains serialized with server context access; mmap removes an extra buffer but not the required device-to-host transfer.

Temporary files, metadata, and committed payloads all count toward the configured capacity. Incomplete files are ignored and cleaned up during startup recovery. Files and directories use owner-only permissions. Graceful shutdown drains committed work where practical; an interrupted in-flight entry is safely absent after restart.

### Cost-aware, observed-use retention

Use a GreedyDual-Size-Frequency-like priority with a cache-wide aging clock. The useful work of snapshot `p` is marginal: it is the estimated prompt work saved relative to the best retained ancestor fallback `a`, minus any additional restore cost.

```text
priority(p) = aging_clock
            + (initial_marginal_benefit(p) + accumulated_actual_benefit(p))
              / payload_bytes(p)
```

`initial_marginal_benefit` is a small one-use prior for admission. Each successful SSD restore adds the observed or estimated net benefit over the fallback. The cache evicts the lowest priority entries until capacity is satisfied and advances the aging clock to the evicted priority.

When a snapshot is inserted or evicted, only its nearby lineage relationships need recalculation. This retains local density awareness: a snapshot's benefit is the recomputation gap it uniquely covers, rather than a fixed global start/tip distribution. A shared system prompt accumulates direct hits across branches and is deduplicated, while a large unique tip must justify its bytes through larger or repeated marginal benefit.

### Fixed SSD-versus-RAM selection threshold and observability

Before restoring state for a request, the server probes active-slot, RAM-cache, and SSD candidates without consuming them. Let `n_mem` be the reusable prefix length of the best active or RAM candidate and `n_ssd` be that of the best exact SSD candidate. The server exposes a fixed `N`-token SSD prefix-advantage setting, defaulting to the configured server batch size, and selects SSD only when:

```text
n_ssd >= n_mem + N
```

This initial rule deliberately favors RAM unless SSD avoids a meaningful, configured amount of additional prompt evaluation. It is simple and predictable while measurements are collected. A future change can replace or augment it with system- and model-aware timing estimates. Active state wins ties, followed by RAM, then SSD.

Expose cache size, entry count, lookup hits/misses, capture/restore timing, write failures, and eviction reasons through server logs and metrics. No request API changes are introduced.

## Risks / Trade-offs

- [Large state capture pauses inference work] -> Reject candidates that have not advanced by `N` tokens beyond their durable fallback, capture only admitted candidates, bound in-flight work, and keep disk sync off the server context path after capture.
- [Writable mmap behavior differs by platform] -> Isolate mapping behind a portable storage abstraction and provide a bounded-buffer fallback where writable mappings are unavailable.
- [A cryptographic prefix digest collision restores a wrong state] -> Use a domain-separated 128-bit cryptographic digest; the residual probability is accepted explicitly.
- [Cheap model identity misses an unusual in-place model replacement] -> Include file identity and metadata in the compatibility key, reject restore failures, and document that the directory is local and single-owner.
- [Exact identical prompts cannot use a tip without rollback] -> Use the preceding strict-prefix snapshot and measure the resulting recomputation before adding complexity.
- [Unproven snapshots crowd out useful entries] -> Apply one-use admission priority, byte accounting, and immediate eviction of lower-value candidates.
- [A fixed SSD prefix threshold is suboptimal for some disks or models] -> Expose it as configuration, document the rule, and collect selection timing for a future adaptive policy.
- [SSD cache data contains sensitive prompt-derived state] -> Use owner-only permissions and document the directory as sensitive local data.

## Migration Plan

The feature is disabled by default. Enabling the directory and limit creates a new cache independently of existing RAM prompt-cache settings. Existing server behavior remains unchanged when it is disabled.

Rollback consists of disabling the SSD cache configuration and removing its directory after the server has stopped. Snapshot files are self-validating; an older cache format, incompatible model, or failed restore is ignored rather than migrated in place.

## Open Questions

- Select the portable cryptographic digest implementation and writable-mmap abstraction without adding an undesirable runtime dependency.
- Calibrate the automatic admission prior and later long-context snapshot sparsity using benchmark measurements.
- Confirm through model-specific tests that strict-prefix restore is sufficient for all intended SWA, recurrent, hybrid, draft, and speculative configurations.
