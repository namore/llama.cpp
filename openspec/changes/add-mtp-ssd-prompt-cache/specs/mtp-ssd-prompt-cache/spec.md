## ADDED Requirements

### Requirement: Complete MTP SSD snapshot support
When llama-server runs a supported `draft-mtp` configuration with SSD prompt caching enabled, it SHALL persist and restore the complete stable per-sequence MTP state needed to resume speculative decoding for a text-only prompt prefix. The snapshot SHALL include target sequence state, every independent MTP-context sequence state, and a versioned MTP implementation-state payload.

#### Scenario: Qwen MTP snapshot round trip
- **WHEN** a supported Qwen3.5/3.6 dense or MoE MTP slot reaches the stable post-decode snapshot point
- **THEN** the SSD cache SHALL persist its target KV state, separate MTP KV state, and validated MTP handoff state and restore all of them before the slot resumes prompt processing

#### Scenario: MTP state payload is invalid
- **WHEN** a selected SSD entry has an invalid or incompatible MTP implementation-state payload
- **THEN** the server SHALL clear the attempted restored sequence state, treat the entry as a restore failure, and continue with normal prompt processing

### Requirement: Shared-KV MTP snapshot support
For a supported target-shared MTP configuration, the SSD cache SHALL persist shared KV state exactly once through its target-context owner and SHALL persist the MTP implementation-state payload. It SHALL record the shared-KV topology as part of entry compatibility and SHALL not require an independent draft-KV payload.

#### Scenario: Gemma 4 Assistant MTP snapshot round trip
- **WHEN** a supported Gemma 4 Assistant MTP slot reaches the stable post-decode snapshot point
- **THEN** the SSD cache SHALL capture target-owned shared KV state and MTP handoff state, and SHALL restore them without serializing a duplicate assistant KV payload

#### Scenario: KV topology differs
- **WHEN** an SSD entry was created with a different MTP KV topology than the loaded server
- **THEN** the cache SHALL reject the entry as incompatible and SHALL not restore it

### Requirement: MTP snapshot compatibility isolation
The SSD cache SHALL version MTP snapshot state and SHALL include the speculative execution profile in entry compatibility. The profile SHALL distinguish non-speculative, separate-KV MTP, and target-shared MTP snapshots, and SHALL identify MTP/draft model weights when they are distinct from target model weights.

#### Scenario: MTP model or state schema changes
- **WHEN** an SSD entry's MTP/draft model identity or MTP state schema does not match the loaded server
- **THEN** the cache SHALL treat the entry as incompatible and SHALL not make it available for lookup or restore

#### Scenario: Existing snapshot format is encountered
- **WHEN** startup recovery encounters an SSD snapshot from a format that does not describe the required MTP profile
- **THEN** the cache SHALL ignore or clean that snapshot safely without preventing server startup

### Requirement: Explicit unsupported-MTP SSD-cache disablement
When `--cache-ssd-dir` is requested and the initialized `draft-mtp` configuration cannot provide a complete persistent SSD snapshot contract, llama-server SHALL disable SSD prompt caching before it opens, locks, recovers, creates, or modifies the configured cache directory. It SHALL emit a startup warning explaining that SSD caching, not MTP inference, is disabled and identifying the unsupported MTP model or configuration.

#### Scenario: Unsupported MTP requests SSD cache
- **WHEN** llama-server is started with `--cache-ssd-dir` and an unsupported `draft-mtp` configuration
- **THEN** it SHALL continue serving MTP inference, SHALL not initialize the SSD cache service or access the cache directory, and SHALL log an actionable SSD-cache-disabled warning

#### Scenario: Supported MTP requests SSD cache
- **WHEN** llama-server is started with `--cache-ssd-dir` and a supported MTP snapshot capability
- **THEN** it SHALL initialize the SSD cache service and permit text-only MTP slots to use lookup, restore, and stable post-decode entry
