## Context

The SSD prompt cache persists target sequence state and an optional independent draft-context state. It currently creates the cache service whenever `--cache-ssd-dir` is supplied, but its lookup and entry paths deliberately exclude all speculative slots because the speculative implementation has private per-sequence state that is not in either llama context.

`draft-mtp` has one such state: `pending_h`, the target hidden-state row used to pair the first token of the next MTP batch. Qwen3.5/3.6 dense and MoE MTP use a separate MTP KV context. Gemma 4 Assistant uses the same MTP driver but its assistant context shares target KV cells, so the target state owns the shared KV and there is no independent draft KV payload to persist. MTP model weights may also be supplied by a draft/assistant model, which is not part of the current SSD compatibility key.

The existing common speculative state hooks are intended for in-memory checkpoints, have no capability query, and their restore operation cannot report malformed data. The server therefore cannot safely decide whether an SSD snapshot is complete or distinguish a restore failure from a speculative-state rejection.

## Goals / Non-Goals

**Goals:**

- Enable durable, text-only SSD prompt-cache reuse for supported `draft-mtp` server configurations.
- Persist and validate the MTP driver's stable per-sequence handoff state together with all required KV state.
- Support Qwen separate-KV and Gemma 4 Assistant shared-KV MTP topologies through one capability contract.
- Disable an SSD cache requested with unsupported MTP before any cache-directory access and explain the reason in startup diagnostics.
- Prevent snapshot reuse across a different MTP model, state schema, or KV-sharing topology.

**Non-Goals:**

- Enable SSD caching for every speculative implementation or arbitrary mixtures of speculative implementations.
- Add MTP execution support to Qwen architectures that do not provide MTP heads/graphs.
- Persist in-flight drafted-token rollback checkpoints, sampler state, or multimodal prompts.
- Change llama public APIs, request APIs, or manual cache-entry controls.

## Decisions

### A common speculative SSD-state capability contract

Add an internal common-layer contract that reports whether the initialized speculative configuration can produce and validate one complete, stable per-sequence SSD state. The contract supplies a versioned opaque byte payload and reports its KV topology: no draft KV, separate draft KV, or target-shared draft KV. Restore is fallible and validates the payload before mutating implementation state.

The MTP implementation will implement this contract by serializing a small self-describing record containing a magic/version, embedding width, and that sequence's `pending_h` float row. It will reject a malformed version, width, or length. Transient verification rows, draft candidates, and sampler state are deliberately excluded: they are settled or rebuilt before the post-decode snapshot point.

This replaces the use of the checkpoint-only get/set helpers for SSD snapshots; compatibility remains internal to `common` and `llama-server`.

Alternatives considered:

- Treat MTP as target-plus-draft KV only. This resumes with an invalid hidden-state handoff and gives the server no complete-state guarantee.
- Reconstruct `pending_h` from the restored KV. That needs an extra model evaluation, differs by MTP topology, and undermines the cache restore path.
- Serialize all speculative implementation memory generically. It would capture unstable, implementation-private state and creates a broad unsupported persistence ABI.

### Topology-aware MTP snapshots

Extend the SSD cache entry and staging format to carry an optional speculative-state payload in addition to target and draft payloads. All three lengths participate in capacity accounting, checksums, atomic publication, recovery validation, and restore failure handling.

For separate-KV MTP (Qwen), capture target KV, MTP-context KV, and MTP state. For target-shared MTP (Gemma 4 Assistant), capture target KV and MTP state only; the shared assistant KV is restored through the target context and the cache MUST NOT serialize it as an independent draft payload. Snapshot metadata records this topology explicitly.

Restore loads context payloads first, validates/restores the speculative payload second, and commits the slot's prompt prefix only after all required state has succeeded. Any failure clears the attempted sequence state and falls back to normal prompt processing.

Alternatives considered:

- Always serialize `ctx_dft`. Shared Gemma KV serializers intentionally have no independent KV bytes, and relying on that incidental behavior does not make topology compatibility explicit.
- Introduce a Gemma-specific cache implementation. The MTP handoff state is common; a topology descriptor keeps storage and server selection unified.

### Compatibility binds the complete MTP execution profile

Create a new SSD snapshot format/state-layout revision. Its compatibility record includes the target model identity, ordered adapter identity, MTP/draft model identity when one is used, speculative state schema/version, and KV topology, in addition to existing context/KV settings. Old format entries and entries with a mismatched profile are safely ignored and cleaned during recovery rather than migrated.

This prevents a cache directory from mixing ordinary decoding snapshots with MTP snapshots, Qwen separate-KV snapshots with Gemma shared-KV snapshots, or MTP snapshots made from different assistant/sidecar weights.

### Explicit startup gating and diagnostics

After speculative initialization and before creating `server_ssd_prompt_cache`, the server evaluates the initialized configuration's SSD-state capability. Non-speculative text servers retain existing behavior. A supported MTP capability permits SSD cache construction and enables the existing metadata selection and stable post-decode entry paths for text-only slots.

If `--cache-ssd-dir` was requested with an MTP configuration that lacks complete SSD-state support, the server SHALL not construct the cache service. It SHALL emit a warning naming the requested SSD cache and unsupported `draft-mtp` configuration, for example: `SSD prompt cache disabled: --cache-ssd-dir was requested, but draft-mtp does not support complete persistent state snapshots for this model/configuration`. Consequently it does not create, lock, recover, or mutate the directory. The same capability mechanism can reject unsupported composite speculative configurations with a specific reason.

Alternatives considered:

- Keep the service alive and silently bypass speculative slots. This is the current confusing behavior and can still lock or alter a directory despite providing no cache benefit.
- Fail server startup. MTP itself remains valid; disabling only the optional cache preserves availability.

### Supported-model rollout and verification

The first supported profiles are Qwen3.5/3.6 dense, Qwen3.5/3.6 MoE, and Gemma 4 Assistant configurations that initialize `draft-mtp` successfully. The implementation will expose capabilities rather than architecture name checks, but model-backed tests establish these profiles and shared-KV behavior. Other MTP architectures are enabled only when they satisfy the same round-trip contract and tests.

## Risks / Trade-offs

- [An MTP restore can leave one context restored and the driver state invalid] → Validate the state envelope and clear all attempted sequence state on any restore failure before normal prompt evaluation.
- [Shared KV is serialized twice or restored in the wrong owner] → Record topology, omit shared draft payloads, and test that Gemma restores through target state only.
- [A changed MTP sidecar is reused with a stable target file] → Include the draft/assistant model identity in the compatibility record.
- [The new binary layout invalidates existing SSD entries] → Version the format and safely clean incompatible entries; cache contents are disposable by design.
- [Composite speculative configurations have more than one persistent state] → Reject them during startup capability evaluation until an aggregate state format is implemented.
- [The warning is mistaken for an MTP failure] → State that only SSD caching is disabled and ordinary MTP inference continues.

## Migration Plan

The new snapshot format is internal and cache directories are disposable. On upgrade, incompatible existing entries are ignored/cleaned, then newly created supported-MTP snapshots use the revised format. Rollback consists of disabling `--cache-ssd-dir` or running an older server; no user data migration is needed.

## Open Questions

- Which currently supported non-Qwen, non-Gemma MTP profiles pass the generic round-trip suite and can be advertised immediately?
- Should unsupported-cache status also be represented in a server properties/metrics response, beyond the required startup warning?
