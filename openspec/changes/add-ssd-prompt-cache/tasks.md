## 1. Configuration and cache identity

- [x] 1.1 Add the SSD cache directory, MiB limit, and `--cache-ssd-prefix-advantage` server parameters, defaulting the advantage to the configured batch size, with validation, environment variables, and server documentation.
- [x] 1.2 Define the fixed-version binary snapshot file format, cache-format version, compatibility record, exclusive cache-directory lock, and owner-only cache directory setup.
- [x] 1.3 Implement cheap model-file identity and adapter-stack fingerprint construction without making the llama.cpp build commit a compatibility gate.
- [x] 1.4 Add a domain-separated cryptographic 128-bit prefix-digest utility and tests for incremental request-prefix hashing.

## 2. Persistent snapshot storage

- [x] 2.1 Create dedicated SSD cache modules with metadata-only `lookup` and stable-state `enter` interfaces, keeping storage, hashing, lineage, policy, recovery, and filesystem access private to those modules.
- [x] 2.2 Implement immutable snapshot metadata, parent links, exact-prefix deduplication, startup scanning, and metadata-only lookup indexes.
- [x] 2.3 Implement worker-owned temporary mapped payload creation, integrity verification, synchronization, atomic publication, and cleanup of incomplete or corrupt entries.
- [x] 2.4 Implement one bounded private RAM staging buffer, one asynchronous commit worker, and mapped-file persistence; drop candidates while the worker is busy and disable SSD caching when staging memory is unavailable.
- [x] 2.5 Persist and restore target and draft sequence state, and bypass SSD caching for speculative configurations without a complete stable save/restore interface, rejecting compatibility mismatches and failed restores safely.

## 3. Admission, lineage, and eviction

- [x] 3.1 Track exact-prefix lineage parentage and payload-independent ancestry metadata across insertions, evictions, and restart recovery.
- [x] 3.2 Implement candidate preflight, duplicate suppression, the prefix-advantage interval guard relative to the deepest retained or in-flight ancestor, eviction-before-rejection capacity reservation, and one-use marginal-benefit admission without querying state size or serializing rejected candidates.
- [x] 3.3 Implement GreedyDual-Size-Frequency-like aging, marginal fallback benefit accounting, and localized priority updates after lineage changes.

## 4. Server lifecycle and source selection

- [x] 4.1 Invoke SSD `enter` for stable text slot state at the end of successful post-decode processing, including active long-lived slots.
- [x] 4.2 Exclude multimodal states and ensure candidate identity reflects the prefix actually evaluated in KV state.
- [x] 4.3 Refactor RAM prompt-cache probing so active-slot, RAM, and SSD candidates can be compared without consuming or loading them.
- [x] 4.4 Select SSD only when its reusable prefix exceeds the best active/RAM candidate by the configured token advantage, apply active/RAM/SSD tie-breaking, and restore only the winner.
- [x] 4.5 Implement strict-prefix SSD restore and the exact-tip fallback that preserves the final-token logits requirement without general rollback checkpoint persistence.

## 5. Observability and resilience

- [x] 5.1 Add SSD cache logs and metrics for size, entries, lookup hits/misses, capture and restore timing, write failures, admissions, and evictions.
- [x] 5.2 Handle cache I/O errors, unavailable staging memory, failed restore cleanup, graceful shutdown, and interrupted-write recovery without interrupting normal prompt processing.
- [x] 5.3 Verify disabled SSD-cache mode leaves existing RAM prompt-cache behavior unchanged.

## 6. Tests and validation

- [x] 6.1 Add unit tests for identity, deduplication, lineage parentage, capacity accounting, and observed-use eviction priority.
- [x] 6.2 Add storage tests for atomic publication, startup recovery, corrupt entries, incompatible model/configuration, and adapter mismatch.
- [x] 6.3 Add server integration tests for restart reuse, active-slot capture, strict-prefix matching, identical-prompt fallback, and RAM-versus-SSD source selection.
- [x] 6.4 Add entry-spacing and source-selection boundary tests for SSD candidates just below and at the configured prefix-advantage threshold.
- [x] 6.5 Add pressure tests for many short independent conversations, a deduplicated shared system prompt across branches, and one long conversation that exhausts the cache alone.
- [x] 6.6 Add text-only scope tests covering multimodal bypass, supported versus unsupported draft/speculative state, busy-worker drops, staging-memory failure, and disabled-cache regression behavior.
- [x] 6.7 Verify the dedicated-module boundary by testing SSD cache behavior through its lookup and entry interfaces without changing core llama APIs.
- [x] 6.8 Benchmark capture, staged-commit latency, restore, long-context reuse, staging-memory bounds, and RAM-versus-SSD threshold choices to calibrate defaults and validate memory bounds.
