## 1. Speculative-state capability

- [x] 1.1 Define an internal common speculative SSD-state capability, including versioned payload capture/validated restore and a draft-KV topology descriptor.
- [x] 1.2 Implement the MTP capability by serializing and validating each sequence's `pending_h` handoff state.
- [x] 1.3 Identify separate-KV and target-shared MTP contexts through the capability contract, including Gemma 4 Assistant shared-KV behavior.
- [x] 1.4 Add focused common-layer tests for MTP state round trips and malformed, width-mismatched, or version-mismatched payload rejection.

## 2. SSD snapshot format and compatibility

- [x] 2.1 Revise SSD cache snapshot metadata, staging storage, byte accounting, integrity checks, worker persistence, recovery, and restore to carry an optional speculative-state payload.
- [x] 2.2 Store the MTP execution profile in cache compatibility, including state schema, KV topology, and distinct MTP/draft model identity.
- [x] 2.3 Capture target and independent draft KV only when required by the advertised topology; capture target-owned shared KV once for Gemma.
- [x] 2.4 Make speculative-payload restore failure retire/fail the entry safely and leave the slot clear for ordinary prompt processing.
- [x] 2.5 Extend SSD cache module tests for payload accounting, integrity/recovery, profile incompatibility, and shared-KV entry semantics.

## 3. Server capability gating and integration

- [x] 3.1 Evaluate SSD snapshot capability after speculative initialization and before constructing the SSD cache service.
- [x] 3.2 When requested `draft-mtp` lacks complete persistent-state support, skip SSD cache construction and emit an actionable warning that MTP inference remains enabled while SSD caching is disabled.
- [x] 3.3 Keep the unsupported-MTP path free of cache-directory creation, locking, recovery, and mutation.
- [x] 3.4 Enable metadata lookup, selected restore, and stable post-decode entry for text-only slots with supported MTP capabilities.
- [x] 3.5 Restore MTP implementation state only after required context state succeeds; on any failure clear attempted state and fall back to prompt evaluation.

## 4. End-to-end coverage and documentation

- [x] 4.1 Add server coverage asserting unsupported MTP plus `--cache-ssd-dir` logs the disablement warning and does not access the configured directory.
- [x] 4.2 Add model-backed SSD cache round-trip coverage for Qwen3.5/3.6 dense and MoE MTP profiles, including prompt reuse after restart where fixtures permit.
- [x] 4.3 Add model-backed SSD cache round-trip coverage for Gemma 4 Assistant MTP, verifying target-owned shared-KV capture and restore.
- [x] 4.4 Update server SSD-cache documentation to describe supported MTP use and the explicit unsupported-MTP warning behavior.

## 5. Verification

- [x] 5.1 Build affected server and common targets, then run SSD cache unit/integration tests and MTP speculative tests.
- [x] 5.2 Run regression coverage for ordinary non-speculative SSD caching to confirm the snapshot-format revision preserves existing behavior.
