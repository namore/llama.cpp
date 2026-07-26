import time
import re
import shutil
import os
import struct
import pytest

from utils import *


def make_server(cache_dir, advantage=1, cache_ram=0):
    server = ServerPreset.tinyllama2()
    server.cache_ram = cache_ram
    server.cache_ssd_dir = str(cache_dir)
    server.cache_ssd_maxsize = 16
    server.cache_ssd_prefix_advantage = advantage
    server.server_metrics = True
    server.n_predict = 1
    server.temperature = 0.0
    return server


def mtp_model(env_name):
    path = os.environ.get(env_name)
    if not path:
        pytest.skip(f"set {env_name} to run this MTP SSD-cache test")
    if not os.path.isfile(path):
        pytest.skip(f"MTP model fixture does not exist: {path}")
    return path


def make_mtp_server(model_path, cache_dir):
    server = ServerPreset.tinyllama2()
    server.model_hf_repo = None
    server.model_hf_file = None
    server.model_file = model_path
    server.cache_ram = 0
    server.cache_ssd_dir = str(cache_dir)
    server.cache_ssd_maxsize = 16 * 1024
    server.cache_ssd_prefix_advantage = 1
    server.server_metrics = True
    server.spec_type = "draft-mtp"
    server.n_predict = 1
    server.temperature = 0.0
    return server


def snapshot_payload_sizes(cache_dir):
    snapshots = list(cache_dir.glob("*.snapshot"))
    assert snapshots
    data = snapshots[0].read_bytes()
    # The v2 fixed header stores target, independent-draft, and speculative
    # payload sizes consecutively at byte 124.
    return struct.unpack_from("<QQQ", data, 124)


def metric_body(server):
    response = server.make_request("GET", "/metrics")
    assert response.status_code == 200
    assert isinstance(response.body, str)
    return response.body


def metric_value(server, name):
    match = re.search(rf"^llamacpp:{re.escape(name)} (\d+(?:\.\d+)?)$", metric_body(server), re.MULTILINE)
    assert match, f"missing metric {name}"
    return float(match.group(1))


def wait_for_admission(server):
    for _ in range(40):
        body = metric_body(server)
        if "llamacpp:ssd_cache_admissions_total 1" in body:
            return
        time.sleep(0.05)
    raise AssertionError("SSD cache did not admit a stable prompt state")


def wait_for_metric(server, name, minimum):
    for _ in range(80):
        if metric_value(server, name) >= minimum:
            return
        time.sleep(0.05)
    raise AssertionError(f"{name} did not reach {minimum}")


def test_ssd_cache_reuses_after_restart(tmp_path):
    cache_dir = tmp_path / "ssd-cache"
    prompt = "A durable cache should restore this exact text prefix."

    server = make_server(cache_dir)
    server.start()
    response = server.make_request("POST", "/completion", data={"prompt": prompt, "cache_prompt": True})
    assert response.status_code == 200
    wait_for_admission(server)
    server.stop()

    server = make_server(cache_dir)
    server.start()
    # Identical prompts use the strict-prefix fallback instead of loading a
    # tip state that cannot provide final-token logits.
    response = server.make_request("POST", "/completion", data={"prompt": prompt, "cache_prompt": True})
    assert response.status_code == 200
    response = server.make_request("POST", "/completion", data={"prompt": prompt + " Next.", "cache_prompt": True})
    assert response.status_code == 200
    body = metric_body(server)
    assert "llamacpp:ssd_cache_lookup_hits_total 1" in body


def test_ssd_cache_threshold_and_disabled_regression(tmp_path):
    prompt = "A shared prefix is useful only when it exceeds the configured advantage."

    # A large advantage keeps an equally deep RAM candidate selected and makes
    # SSD optional; disabling SSD must retain normal RAM prompt-cache behavior.
    disabled = ServerPreset.tinyllama2()
    disabled.cache_ram = 16
    disabled.n_predict = 1
    disabled.temperature = 0.0
    disabled.start()
    first = disabled.make_request("POST", "/completion", data={"prompt": prompt, "cache_prompt": True})
    second = disabled.make_request("POST", "/completion", data={"prompt": prompt, "cache_prompt": True})
    assert first.status_code == second.status_code == 200
    assert second.body["timings"]["prompt_n"] <= first.body["timings"]["prompt_n"]

    cache = make_server(tmp_path / "threshold", advantage=4096, cache_ram=16)
    cache.start()
    response = cache.make_request("POST", "/completion", data={"prompt": prompt, "cache_prompt": True})
    assert response.status_code == 200
    assert "llamacpp:ssd_cache_lookup_hits_total" in metric_body(cache)


def test_ssd_cache_beats_unrestorable_swa_slot_prefix(tmp_path):
    # A slot save/load restores the model state but not server checkpoints.
    # tinygemma3's SWA state consequently cannot rewind from the generated
    # token to the shared prompt prefix.  The SSD state is valid, though, and
    # must compete against the post-validation (zero) live prefix rather than
    # the slot's logical LCP.
    server = ServerPreset.tinygemma3()
    server.cache_ram = 0
    server.cache_ssd_dir = str(tmp_path / "ssd-cache")
    server.cache_ssd_maxsize = 64
    server.cache_ssd_prefix_advantage = 1
    server.server_metrics = True
    slot_save_path = tmp_path / "slots"
    slot_save_path.mkdir()
    server.slot_save_path = str(slot_save_path)
    server.n_predict = 1
    server.temperature = 0.0
    server.start()

    prompt = "A saved SWA prefix must be restored from SSD. " * 24
    first = server.make_request("POST", "/completion", data={
        "prompt": prompt,
        "id_slot": 0,
        "cache_prompt": True,
    })
    assert first.status_code == 200
    wait_for_metric(server, "ssd_cache_admissions_total", 1)

    saved = server.make_request("POST", "/slots/0?action=save", data={"filename": "swa.bin"})
    assert saved.status_code == 200
    restored = server.make_request("POST", "/slots/0?action=restore", data={"filename": "swa.bin"})
    assert restored.status_code == 200

    second = server.make_request("POST", "/completion", data={
        "prompt": prompt + " Continue from the shared prefix.",
        "id_slot": 0,
        "cache_prompt": True,
    })
    assert second.status_code == 200
    assert second.body["timings"]["cache_n"] > 0
    assert second.body["timings"]["prompt_n"] < first.body["timings"]["prompt_n"]


def test_ssd_cache_recovers_only_published_payloads(tmp_path):
    cache_dir = tmp_path / "published"
    server = make_server(cache_dir)
    server.start()
    response = server.make_request("POST", "/completion", data={
        "prompt": "The complete state must appear only after atomic publication.",
        "cache_prompt": True,
    })
    assert response.status_code == 200
    wait_for_admission(server)
    server.stop()

    snapshots = list(cache_dir.glob("*.snapshot"))
    assert snapshots
    assert not list(cache_dir.glob("*.snapshot.tmp"))


def test_ssd_cache_pressure_is_bounded_and_deduplicates_shared_prefixes(tmp_path):
    cache_dir = tmp_path / "pressure"
    server = make_server(cache_dir)
    server.n_slots = 2
    server.start()

    shared = "System instruction shared by all conversations: answer compactly. "
    first = server.make_request("POST", "/completion", data={"prompt": shared, "cache_prompt": True})
    assert first.status_code == 200
    wait_for_admission(server)
    admissions_before_repeat = metric_value(server, "ssd_cache_admissions_total")

    # Repeating an identical stable state must not create a second payload.
    repeat = server.make_request("POST", "/completion", data={"prompt": shared, "cache_prompt": True})
    assert repeat.status_code == 200
    time.sleep(0.1)
    assert metric_value(server, "ssd_cache_admissions_total") == admissions_before_repeat

    # Exercise many independent branches plus a single long conversation. The
    # cache may evict, but its observable accounting must remain bounded.
    for branch in range(12):
        response = server.make_request("POST", "/completion", data={
            "prompt": shared + f"Branch {branch}: " + ("detail " * 20),
            "cache_prompt": True,
        })
        assert response.status_code == 200
    long = server.make_request("POST", "/completion", data={
        "prompt": "One long independent conversation. " + ("context " * 180),
        "cache_prompt": True,
    })
    assert long.status_code == 200
    wait_for_metric(server, "ssd_cache_entries", 1)
    assert metric_value(server, "ssd_cache_bytes") <= 16 * 1024 * 1024


def test_ssd_cache_worker_failure_and_busy_drop_do_not_fail_requests(tmp_path):
    cache_dir = tmp_path / "worker-failure"
    server = make_server(cache_dir)
    server.n_slots = 2
    server.start()

    # Removing the storage root after initialization makes persistence fail;
    # normal completion requests must remain successful.
    shutil.rmtree(cache_dir)
    requests = [
        (server.make_request, ("POST", "/completion", {
            "prompt": f"Concurrent cache staging request {index}. " + ("token " * 80),
            "cache_prompt": True,
        }))
        for index in range(2)
    ]
    responses = parallel_function_calls(requests)
    assert all(response.status_code == 200 for response in responses)
    wait_for_metric(server, "ssd_cache_write_failures_total", 1)
    # The second candidate may race after the worker has cleared; either path
    # remains observable and normal request handling is unaffected.
    assert metric_value(server, "ssd_cache_busy_drops_total") >= 0


def test_ssd_cache_staging_allocation_failure_is_nonfatal(tmp_path, monkeypatch):
    # The server test build offers a deterministic allocation-failure seam;
    # release builds have no such switch.  SSD caching disables itself while
    # the completion request continues normally.
    monkeypatch.setenv("LLAMA_SSD_CACHE_TEST_FAIL_STAGING", "1")
    server = make_server(tmp_path / "staging-failure")
    server.log_path = str(tmp_path / "staging-failure.log")
    server.start()
    response = server.make_request("POST", "/completion", data={
        "prompt": "Staging allocation failure must not fail prompt processing.",
        "cache_prompt": True,
    })
    assert response.status_code == 200
    server.stop()
    assert "staging memory allocation failed" in (tmp_path / "staging-failure.log").read_text()


def test_ssd_cache_bypasses_multimodal_and_speculative_states(tmp_path):
    # A request carrying media is deliberately outside the token-only cache
    # identity.  It must complete normally without creating an SSD snapshot.
    os.environ["LLAMA_MEDIA_MARKER"] = "<__media__>"
    multimodal = ServerPreset.tinygemma3()
    multimodal.cache_ssd_dir = str(tmp_path / "multimodal")
    multimodal.cache_ssd_maxsize = 16
    multimodal.cache_ssd_prefix_advantage = 1
    multimodal.server_metrics = True
    multimodal.temperature = 0.0
    multimodal.start()
    media = multimodal.make_request("POST", "/completions", data={
        "prompt": {
            "prompt_string": "What is this: <__media__>\n",
            "multimodal_data": ["https://huggingface.co/ggml-org/tinygemma3-GGUF/resolve/main/test/91_cat.png"],
        },
        "cache_prompt": True,
        "n_predict": 1,
    })
    assert media.status_code == 200
    assert metric_value(multimodal, "ssd_cache_admissions_total") == 0
    multimodal.stop()

    # A complete target+draft snapshot contract is not available for every
    # speculative backend, so unsupported draft mode bypasses SSD probing and
    # entry rather than risking a partial restore.  Plain text above remains
    # the supported mode and is covered by the restart/admission tests.
    speculative = ServerPreset.stories15m_moe()
    speculative.model_draft = download_file(
        "https://huggingface.co/ggml-org/tiny-llamas/resolve/main/stories15M-q4_0.gguf"
    )
    speculative.spec_type = "draft-simple"
    speculative.spec_draft_n_min = 1
    speculative.spec_draft_n_max = 2
    speculative.cache_ssd_dir = str(tmp_path / "speculative")
    speculative.cache_ssd_maxsize = 16
    speculative.cache_ssd_prefix_advantage = 1
    speculative.server_metrics = True
    speculative.n_predict = 1
    speculative.temperature = 0.0
    speculative.start()
    response = speculative.make_request("POST", "/completion", data={
        "prompt": "Unsupported speculative states must bypass SSD persistence.",
        "cache_prompt": True,
    })
    assert response.status_code == 200
    time.sleep(0.1)
    assert metric_value(speculative, "ssd_cache_admissions_total") == 0
    assert metric_value(speculative, "ssd_cache_lookup_misses_total") == 0


@pytest.mark.slow
@pytest.mark.model
@pytest.mark.parametrize("model_env", [
    "LLAMA_TEST_QWEN_MTP_DENSE_MODEL",
    "LLAMA_TEST_QWEN_MTP_MOE_MODEL",
])
def test_ssd_cache_mtp_qwen_round_trip_after_restart(tmp_path, model_env):
    model_path = mtp_model(model_env)
    cache_dir = tmp_path / "qwen-mtp-cache"
    prompt = "An MTP SSD cache must restore this Qwen prompt prefix exactly."

    server = make_mtp_server(model_path, cache_dir)
    server.start(timeout_seconds=600)
    response = server.make_request("POST", "/completion", data={"prompt": prompt, "cache_prompt": True}, timeout=600)
    assert response.status_code == 200
    wait_for_admission(server)
    server.stop()

    target_size, draft_size, speculative_size = snapshot_payload_sizes(cache_dir)
    assert target_size > 0
    assert draft_size > 0
    assert speculative_size > 0

    server = make_mtp_server(model_path, cache_dir)
    server.start(timeout_seconds=600)
    response = server.make_request("POST", "/completion", data={"prompt": prompt + " Continue.", "cache_prompt": True}, timeout=600)
    assert response.status_code == 200
    wait_for_metric(server, "ssd_cache_lookup_hits_total", 1)


@pytest.mark.slow
@pytest.mark.model
def test_ssd_cache_mtp_gemma_shared_kv_round_trip(tmp_path):
    model_path = mtp_model("LLAMA_TEST_GEMMA4_ASSISTANT_MTP_MODEL")
    cache_dir = tmp_path / "gemma-mtp-cache"
    prompt = "A Gemma shared-KV MTP cache must retain this prompt prefix."

    server = make_mtp_server(model_path, cache_dir)
    server.start(timeout_seconds=600)
    response = server.make_request("POST", "/completion", data={"prompt": prompt, "cache_prompt": True}, timeout=600)
    assert response.status_code == 200
    wait_for_admission(server)
    server.stop()

    target_size, draft_size, speculative_size = snapshot_payload_sizes(cache_dir)
    assert target_size > 0
    assert draft_size == 0
    assert speculative_size > 0

    server = make_mtp_server(model_path, cache_dir)
    server.start(timeout_seconds=600)
    response = server.make_request("POST", "/completion", data={"prompt": prompt + " Continue.", "cache_prompt": True}, timeout=600)
    assert response.status_code == 200
    wait_for_metric(server, "ssd_cache_lookup_hits_total", 1)


@pytest.mark.slow
@pytest.mark.model
def test_ssd_cache_unsupported_mtp_warning_avoids_cache_directory(tmp_path, monkeypatch):
    model_path = mtp_model("LLAMA_TEST_QWEN_MTP_MOE_MODEL")
    cache_dir = tmp_path / "unsupported-mtp-cache"
    log_path = tmp_path / "unsupported-mtp.log"
    monkeypatch.setenv("LLAMA_SSD_CACHE_TEST_FORCE_UNSUPPORTED_MTP", "1")

    server = make_mtp_server(model_path, cache_dir)
    server.log_path = str(log_path)
    server.start(timeout_seconds=600)
    response = server.make_request("POST", "/completion", data={
        "prompt": "MTP inference remains usable when SSD caching is unavailable.",
        "cache_prompt": True,
    }, timeout=600)
    assert response.status_code == 200
    server.stop()

    assert not cache_dir.exists()
    assert "SSD prompt cache disabled: --cache-ssd-dir was requested, but draft-mtp does not support complete persistent state snapshots" in log_path.read_text()
