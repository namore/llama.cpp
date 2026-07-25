#include "server-ssd-cache.h"

int main() {
    const llama_tokens tokens = { 1, 42, -7, 99 };

    server_ssd_prefix_hasher incremental;
    for (const auto token : tokens) {
        incremental.update(token);
    }
    const auto digest = server_ssd_prefix_digest(tokens);
    if (!(incremental.finish() == digest)) return 1;
    const server_ssd_cache_digest expected = {{
        0xae, 0x3d, 0xde, 0xf1, 0xea, 0x33, 0x3f, 0xe1,
        0x32, 0x21, 0x87, 0xf5, 0x91, 0xa4, 0x89, 0x69,
    }};
    if (!(digest == expected)) return 1;

    auto changed = tokens;
    changed.back()++;
    if (server_ssd_prefix_digest(tokens) == server_ssd_prefix_digest(changed)) return 1;

    // A prefix digest is unambiguous even when two prefixes have the same
    // token bytes before their final element.
    changed.pop_back();
    if (server_ssd_prefix_digest(tokens) == server_ssd_prefix_digest(changed)) return 1;
    return 0;
}
