#include "server-ssd-cache.h"

#include <filesystem>
#include <fstream>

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

    if (server_ssd_cache_should_restore(100, 110, 119, 10)) return 1;
    if (!server_ssd_cache_should_restore(100, 110, 120, 10)) return 1;
    if (server_ssd_cache_should_restore(100, 110, 110, 1)) return 1;
    if (server_ssd_cache_should_enter(119, 110, 10)) return 1;
    if (!server_ssd_cache_should_enter(120, 110, 10)) return 1;

    server_ssd_cache_compatibility compatibility;
    server_ssd_cache_config disabled;
    server_ssd_prompt_cache no_cache(disabled, compatibility);
    if (no_cache.enabled()) return 1;

    const auto directory = std::filesystem::temp_directory_path() / "llama-server-ssd-cache-test";
    std::error_code ignored;
    std::filesystem::remove_all(directory, ignored);
    std::filesystem::create_directories(directory);
    {
        // Corrupt entries are ignored and cleaned during startup recovery.
        std::ofstream(directory / "broken.snapshot", std::ios::binary) << "not a snapshot";
        server_ssd_cache_config config;
        config.directory = directory.string();
        config.max_bytes = 1024 * 1024;
        config.prefix_advantage = 1;
        server_ssd_prompt_cache first(config, compatibility);
        if (!first.enabled() || std::filesystem::exists(directory / "broken.snapshot")) return 1;

        // The cache directory has a single live owner.
        server_ssd_prompt_cache second(config, compatibility);
        if (second.enabled()) return 1;
    }
    {
        server_ssd_cache_config config;
        config.directory = directory.string();
        config.max_bytes = 1024 * 1024;
        config.prefix_advantage = 1;
        server_ssd_prompt_cache after_release(config, compatibility);
        if (!after_release.enabled()) return 1;
    }
    std::filesystem::remove_all(directory, ignored);
    return 0;
}
