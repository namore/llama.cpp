#include "speculative.h"

#include <cstring>
#include <vector>

int main() {
    const std::vector<float> expected = { 1.0f, -2.5f, 3.25f, 0.0f };
    std::vector<uint8_t> payload;
    if (!common_speculative_mtp_ssd_state_capture(expected, payload)) return 1;

    std::vector<float> restored = { 9.0f };
    if (!common_speculative_mtp_ssd_state_restore(uint32_t(expected.size()), payload, restored) || restored != expected) return 1;

    const std::vector<float> unchanged = restored;
    auto malformed = payload;
    malformed[0] ^= 1;
    if (common_speculative_mtp_ssd_state_restore(uint32_t(expected.size()), malformed, restored) || restored != unchanged) return 1;

    malformed = payload;
    malformed.resize(malformed.size() - 1);
    if (common_speculative_mtp_ssd_state_restore(uint32_t(expected.size()), malformed, restored) || restored != unchanged) return 1;

    malformed = payload;
    const uint32_t wrong_width = uint32_t(expected.size() + 1);
    memcpy(malformed.data() + 12, &wrong_width, sizeof(wrong_width));
    if (common_speculative_mtp_ssd_state_restore(uint32_t(expected.size()), malformed, restored) || restored != unchanged) return 1;

    malformed = payload;
    const uint32_t wrong_version = 2;
    memcpy(malformed.data() + 8, &wrong_version, sizeof(wrong_version));
    if (common_speculative_mtp_ssd_state_restore(uint32_t(expected.size()), malformed, restored) || restored != unchanged) return 1;

    return 0;
}
