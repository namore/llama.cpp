## ADDED Requirements

### Requirement: Optional bounded SSD prompt cache configuration
llama-server SHALL keep SSD prompt caching disabled unless `--cache-ssd-dir` names an SSD cache directory. `--cache-ssd-maxsize` SHALL set a positive maximum size in MiB and default to 102400 MiB. When enabled, the cache SHALL use the configured directory as its only storage root and SHALL enforce the configured capacity across committed entries, metadata, and temporary files. The server SHALL expose a fixed `--cache-ssd-prefix-advantage` setting in tokens, with environment variables `LLAMA_ARG_CACHE_SSD_DIR`, `LLAMA_ARG_CACHE_SSD_MAXSIZE`, and `LLAMA_ARG_CACHE_SSD_PREFIX_ADVANTAGE`. When it is not explicitly configured, the advantage setting SHALL default to the configured server batch size.

#### Scenario: Server starts without SSD cache configuration
- **WHEN** llama-server is started without `--cache-ssd-dir`
- **THEN** it SHALL retain existing prompt-cache behavior without creating SSD cache files

#### Scenario: Server starts with SSD cache configuration
- **WHEN** llama-server is started with `--cache-ssd-dir` and a positive `--cache-ssd-maxsize`
- **THEN** it SHALL initialize a persistent SSD prompt cache rooted at that directory

#### Scenario: Candidate exceeds cache capacity
- **WHEN** an individual snapshot cannot fit within the configured SSD cache capacity
- **THEN** the server SHALL skip that snapshot without exceeding the configured capacity

#### Scenario: SSD prefix-advantage is configured
- **WHEN** the server is started with an SSD prefix-advantage value
- **THEN** it SHALL use that value for snapshot entry spacing and when selecting an SSD candidate over a volatile candidate

#### Scenario: SSD prefix-advantage uses its default
- **WHEN** the server is started without an explicit SSD prefix-advantage value
- **THEN** it SHALL use the configured server batch size as the SSD prefix-advantage

### Requirement: Encapsulated SSD cache implementation
The SSD prompt-cache feature SHALL encapsulate storage, state metadata, prefix hashing, lineage, admission, eviction, recovery, and filesystem access in dedicated server-side cache modules. Integration with existing code SHALL be limited to configuration, cache service lifetime, stable post-decode entry, source selection, and diagnostics. The feature SHALL use existing sequence-state APIs and SHALL not require changes to public llama APIs or unrelated model-execution code.

#### Scenario: SSD cache is disabled
- **WHEN** SSD prompt caching is not configured
- **THEN** no SSD cache module SHALL alter existing prompt-cache or model-execution behavior

#### Scenario: SSD cache is enabled
- **WHEN** SSD prompt caching is configured
- **THEN** filesystem access and retention policy SHALL be performed by the dedicated SSD cache modules rather than scattered through slot lifecycle code

### Requirement: Durable compatible snapshot persistence
The SSD prompt cache SHALL persist complete sequence-state snapshots that are self-validating and reusable after a llama-server restart. Each snapshot SHALL contain compatibility metadata for the model identity, sequence-state layout, relevant context and KV configuration, and adapter stack. The cache SHALL reject a snapshot whose compatibility metadata does not match the loaded server configuration or whose state restore fails. It SHALL cache speculative configurations only when their complete required per-slot state can be captured and restored through a stable server-side interface.

#### Scenario: Compatible snapshot survives restart
- **WHEN** a compatible snapshot has completed persistence and the server is restarted with the same model and compatible configuration
- **THEN** the cache SHALL make that snapshot available for lookup after startup recovery

#### Scenario: Incompatible model or adapter state
- **WHEN** a stored snapshot does not match the loaded model, context/KV configuration, or adapter-stack fingerprint
- **THEN** the server SHALL treat it as a cache miss and SHALL not restore its state

#### Scenario: Restore failure
- **WHEN** a snapshot passes metadata checks but sequence-state restoration fails
- **THEN** the server SHALL clear the attempted state, continue with normal prompt processing, and mark the snapshot eligible for cleanup

### Requirement: Exact prefix snapshot identity and deduplication
Each SSD snapshot SHALL record its evaluated prefix token count and a domain-separated cryptographic 128-bit digest of the complete token prefix. A snapshot SHALL be reusable only when the request has at least that token count and the digest of the request prefix at that count is identical. The cache SHALL deduplicate snapshots with the same compatibility key, prefix token count, and prefix digest.

#### Scenario: Exact prefix lookup
- **WHEN** a request contains the complete token prefix represented by a compatible SSD snapshot
- **THEN** lookup SHALL return that snapshot or a deeper compatible exact-prefix snapshot

#### Scenario: Prefix differs before snapshot boundary
- **WHEN** a request differs from a snapshot before the snapshot's recorded token count
- **THEN** lookup SHALL not return that snapshot

#### Scenario: Equivalent snapshot from multiple slots
- **WHEN** multiple slots produce the same compatible prefix snapshot
- **THEN** the SSD cache SHALL retain one deduplicated snapshot payload for that identity

### Requirement: Immutable snapshot ancestry
The SSD cache SHALL assign each accepted snapshot an immutable identifier and parent identifier. Parentage SHALL represent the nearest known earlier exact-prefix snapshot in the same prefix lineage. Parentage SHALL be used for admission and eviction calculations but SHALL not be required to restore a snapshot payload.

#### Scenario: Branching requests
- **WHEN** two requests share a cached prefix and later diverge
- **THEN** the cache SHALL record descendant snapshots with the shared prefix snapshot as their common ancestor when it is the nearest known parent

#### Scenario: Ancestor payload eviction
- **WHEN** a snapshot payload is evicted while retained descendants still reference its ancestry metadata
- **THEN** descendant snapshot payloads SHALL remain independently restorable

### Requirement: Independent stable-state entry
The server SHALL offer each stable post-decode text slot state to the SSD cache independently of active-slot and RAM prompt-cache admission. For a new compatible candidate of prefix length `n`, let `n_prev` be the prefix length of its deepest retained or in-flight exact-prefix SSD ancestor, or zero if no such ancestor exists. The SSD cache SHALL reject the candidate before state-size lookup or payload capture when `n < n_prev + N`, where `N` is the configured SSD prefix-advantage. A candidate that reaches this interval MAY still be rejected by duplicate detection, capacity reservation, admission policy, or an active staged/committing write.

#### Scenario: Long-lived active slot
- **WHEN** a text completion remains in an active slot across multiple successful decode passes
- **THEN** the SSD cache SHALL receive stable-state entry opportunities without waiting for RAM-cache eviction or slot replacement

#### Scenario: Duplicate stable prefix
- **WHEN** a stable slot state has the identity of an existing or in-flight SSD snapshot
- **THEN** the SSD cache SHALL not write a duplicate payload

#### Scenario: Candidate is within the snapshot interval
- **WHEN** a new stable slot state advances fewer than `N` tokens beyond its deepest retained or in-flight exact-prefix SSD ancestor
- **THEN** the SSD cache SHALL reject it without looking up its state size or capturing its payload

#### Scenario: Candidate reaches the snapshot interval
- **WHEN** a new stable slot state advances at least `N` tokens beyond its deepest retained or in-flight exact-prefix SSD ancestor
- **THEN** the SSD cache SHALL continue with duplicate detection and admission before deciding whether to capture its payload

### Requirement: Source-aware prompt state selection
Before restoring a reusable prompt state, llama-server SHALL compare available active-slot, RAM-cache, and SSD-cache candidates without reading an SSD payload. Let `n_mem` be the reusable prefix length of the best active or RAM candidate and `n_ssd` be that of the best exact SSD candidate. The server SHALL select SSD only when `n_ssd >= n_mem + N`, where `N` is the configured SSD prefix-advantage value. It SHALL prefer active state over RAM and RAM over SSD when candidates tie.

#### Scenario: RAM candidate remains within the threshold
- **WHEN** an SSD candidate has fewer than `N` additional reusable prefix tokens over the best active or RAM candidate
- **THEN** the server SHALL restore the RAM candidate without reading the SSD payload

#### Scenario: SSD candidate exceeds the threshold
- **WHEN** an SSD candidate has at least `N` additional reusable prefix tokens over the best active or RAM candidate
- **THEN** the server SHALL restore the SSD snapshot

### Requirement: Strict-prefix restore scope
The SSD cache SHALL restore only a snapshot that is a complete prefix of the incoming text request. It SHALL not restore a longer snapshot and truncate it to a shorter LCP. The first version SHALL not persist general prompt rollback checkpoints as part of an SSD snapshot.

#### Scenario: Shortened request
- **WHEN** a request shares only a shorter prefix with a stored SSD snapshot
- **THEN** the server SHALL select an earlier matching snapshot or process the prompt normally instead of truncating the longer SSD state

#### Scenario: Exact identical prompt
- **WHEN** an incoming prompt is exactly the same length as an SSD snapshot and evaluating a final token is required for logits
- **THEN** the server SHALL use an earlier compatible strict-prefix snapshot or process the required suffix normally

### Requirement: Observed-use, size-aware SSD retention
The SSD cache SHALL use an aging, size-aware, frequency-aware admission and eviction policy. A snapshot's retained value SHALL reflect its marginal prompt work saved relative to its best retained ancestor fallback, its successful SSD restores, its restore cost, and its payload bytes. The cache SHALL evict lower-value entries before higher-value entries when capacity is required.

#### Scenario: Reused shared prefix competes with unique tips
- **WHEN** a deduplicated shared prefix has accumulated successful SSD restores and a large unique tip has little or no observed reuse
- **THEN** capacity eviction SHALL prefer the lower marginal-value-per-byte entry

#### Scenario: Successful SSD restore
- **WHEN** an SSD snapshot is selected and restores successfully
- **THEN** the cache SHALL record its marginal observed benefit for subsequent retention decisions

#### Scenario: Candidate loses admission
- **WHEN** a new snapshot's one-use marginal admission value is lower than all entries that would need eviction
- **THEN** the cache SHALL not persist the candidate

### Requirement: Crash-safe cache storage and recovery
The SSD cache SHALL capture an admitted stable state into one bounded private RAM staging buffer and commit it through at most one asynchronous worker. That worker SHALL write new payloads through temporary mapped files and SHALL publish a snapshot only after integrity verification, synchronization, and atomic replacement. Startup recovery SHALL ignore and clean up incomplete, corrupt, and invalid entries. The cache directory and cache-created files SHALL be owner-readable only and exclusively owned by one llama-server process.

#### Scenario: Interrupted snapshot write
- **WHEN** llama-server stops while a snapshot temporary file is being written
- **THEN** the next server start SHALL not expose that snapshot for lookup

#### Scenario: SSD worker is busy
- **WHEN** a stable candidate reaches the SSD cache while another snapshot is staged or being committed
- **THEN** the cache SHALL skip the new candidate without delaying normal prompt processing

#### Scenario: Staging memory is unavailable
- **WHEN** an admitted snapshot cannot allocate its bounded private staging buffer
- **THEN** the server SHALL disable SSD caching for the remainder of the process and continue normal prompt processing

#### Scenario: Corrupt committed entry
- **WHEN** startup recovery or lookup detects a corrupt committed cache entry
- **THEN** the server SHALL treat it as a cache miss and remove or mark it for cleanup without failing server startup

### Requirement: Text-only, single-owner initial scope
The first SSD prompt-cache version SHALL cache only text-only prompt states and SHALL require exclusive ownership of the cache directory by one llama-server process. It SHALL leave multimodal prompts and existing RAM prompt-cache behavior unchanged.

#### Scenario: Multimodal request
- **WHEN** a request contains image, audio, or other multimodal prompt chunks
- **THEN** the SSD cache SHALL not capture or restore an SSD snapshot for that request

#### Scenario: Existing RAM prompt cache without SSD configuration
- **WHEN** RAM prompt caching is enabled and SSD prompt caching is disabled
- **THEN** RAM prompt-cache behavior SHALL remain unchanged

### Requirement: SSD cache edge-case coverage
The SSD prompt-cache test suite SHALL cover pressure and reuse patterns that exercise independent lineages, shared prefixes, and oversized long contexts.

#### Scenario: Many short independent conversations
- **WHEN** many short text conversations produce independent snapshot lineages under a constrained SSD cache limit
- **THEN** the test suite SHALL verify bounded capacity, valid eviction, and continued normal prompt processing

#### Scenario: Shared system prompt
- **WHEN** multiple conversations share an identical system-prompt prefix and diverge afterwards
- **THEN** the test suite SHALL verify snapshot deduplication and retention accounting for the shared prefix

#### Scenario: One long conversation fills the cache
- **WHEN** a single long conversation produces snapshots that individually or collectively exhaust the configured SSD cache limit
- **THEN** the test suite SHALL verify safe admission rejection or eviction without cache corruption or server failure

### Requirement: SSD cache observability
When SSD prompt caching is enabled, llama-server SHALL expose cache entry count, bytes used, lookup hits and misses, capture and restore timing, write failures, and eviction reasons through server diagnostics or metrics.

#### Scenario: Cache activity is observed
- **WHEN** an SSD snapshot is captured, restored, rejected, or evicted
- **THEN** the corresponding cache diagnostics or metrics SHALL reflect the event
