import time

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


def metric_body(server):
    response = server.make_request("GET", "/metrics")
    assert response.status_code == 200
    assert isinstance(response.body, str)
    return response.body


def wait_for_admission(server):
    for _ in range(40):
        body = metric_body(server)
        if "llamacpp:ssd_cache_admissions_total 1" in body:
            return
        time.sleep(0.05)
    raise AssertionError("SSD cache did not admit a stable prompt state")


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
