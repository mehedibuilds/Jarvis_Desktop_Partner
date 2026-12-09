"""Key vault: secrets stay out of settings.json, env fallback, multi-key expansion, hot reload."""
import json
import stat
import sys
from pathlib import Path

import pytest
import yaml

from brain.llm import LLM, build_model_list, model_slots
from brain.vault import FileStore, MemoryStore, Vault, VaultError

ROOT = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((ROOT / "config" / "models.yaml").read_text())
SECRET = "gsk_SUPERSECRETVALUE1234"


def vault(tmp_path, env=None, store=None):
    return Vault(store or MemoryStore(), tmp_path / "settings.json", environ=env or {})


def test_secret_never_written_to_settings_file(tmp_path):
    v = vault(tmp_path)
    kid = v.add_key("groq", SECRET, "main")
    text = (tmp_path / "settings.json").read_text()
    assert SECRET not in text and "1234" in text          # only last 4
    assert v.secret("groq", kid) == SECRET
    assert SECRET not in json.dumps(v.public())


def test_file_store_fallback_is_private_and_flagged(tmp_path):
    store = FileStore(tmp_path / "secrets.json")
    v = vault(tmp_path, store=store)
    v.add_key("groq", SECRET)
    assert v.public()["secure_store"] is False
    if sys.platform != "win32":
        assert stat.S_IMODE((tmp_path / "secrets.json").stat().st_mode) == 0o600


@pytest.mark.parametrize("bad", ["", "short", "has space inside key", "x" * 600])
def test_rejects_bad_keys(tmp_path, bad):
    with pytest.raises(VaultError):
        vault(tmp_path).add_key("groq", bad)


def test_unknown_provider_and_keyless_provider_rejected(tmp_path):
    v = vault(tmp_path)
    for p in ("nope", "ollama"):
        with pytest.raises(VaultError):
            v.add_key(p, SECRET)


def test_remove_deletes_secret(tmp_path):
    v = vault(tmp_path)
    kid = v.add_key("groq", SECRET)
    v.remove_key("groq", kid)
    assert v.secret("groq", kid) is None and v.key_entries("groq") == []
    with pytest.raises(VaultError):
        v.remove_key("groq", kid)


def test_env_key_counts_and_shows_in_public(tmp_path):
    v = vault(tmp_path, env={"GROQ_API_KEY": "gsk_fromenvfile0000"})
    entry = v.public()["providers"]["groq"]["keys"][0]
    assert entry["id"] == "env" and entry["last4"] == "0000"


def test_settings_survive_restart(tmp_path):
    store = MemoryStore()
    v1 = vault(tmp_path, store=store)
    v1.add_key("gemini", "AIzaSyExampleKey123")
    v1.set_model("GROQ_FAST_MODEL", "llama-x")
    v2 = vault(tmp_path, store=store)
    assert v2.value("GROQ_FAST_MODEL") == "llama-x" and len(v2.key_entries("gemini")) == 1


def test_model_value_prefers_settings_over_env(tmp_path):
    v = vault(tmp_path, env={"GROQ_FAST_MODEL": "from-env"})
    assert v.value("GROQ_FAST_MODEL") == "from-env"
    v.set_model("GROQ_FAST_MODEL", "from-ui")
    assert v.value("GROQ_FAST_MODEL") == "from-ui"
    v.set_model("GROQ_FAST_MODEL", "")
    assert v.value("GROQ_FAST_MODEL") == "from-env"


def test_two_keys_become_two_deployments(tmp_path):
    v = vault(tmp_path)
    v.add_key("groq", "gsk_firstfirstfirst")
    v.add_key("groq", "gsk_secondsecond22")
    v.set_model("GROQ_FAST_MODEL", "llama-x")
    models, _ = build_model_list(CFG, v)
    fast = [m for m in models if m["model_name"] == "fast"]
    assert [m["litellm_params"]["api_key"] for m in fast] == ["gsk_firstfirstfirst", "gsk_secondsecond22"]
    assert all(m["litellm_params"]["model"] == "groq/llama-x" for m in fast)


def test_no_model_id_means_no_deployment(tmp_path):
    v = vault(tmp_path)
    v.add_key("groq", "gsk_firstfirstfirst")          # key but no model chosen yet
    models, _ = build_model_list(CFG, v)
    assert models == []


def test_local_model_needs_no_key(tmp_path):
    v = vault(tmp_path, env={"OLLAMA_PRIVATE_MODEL": "qwen2.5:3b"})
    models, _ = build_model_list(CFG, v)
    assert [m["model_name"] for m in models] == ["private"]
    assert "api_key" not in models[0]["litellm_params"]


def test_llm_reload_picks_up_new_key(tmp_path):
    v = vault(tmp_path)
    llm = LLM(lookup=v)
    assert llm.roles == [] and llm.providers == []
    v.set_model("GROQ_FAST_MODEL", "llama-x")
    v.add_key("groq", SECRET)
    llm.reload()
    assert "fast" in llm.roles and llm.providers == ["groq"]
    v.remove_key("groq", v.key_entries("groq")[0]["id"])
    llm.reload()
    assert llm.roles == []


async def test_chat_without_models_says_how_to_fix(tmp_path):
    from brain.llm import NoModelError
    llm = LLM(lookup=vault(tmp_path))
    with pytest.raises(NoModelError, match="Settings"):
        await llm.chat("fast", [{"role": "user", "content": "hi"}])


def test_model_slots_listed_once_with_roles():
    slots = {s["name"]: s for s in model_slots(CFG)}
    assert slots["GEMINI_LONG_MODEL"]["roles"] == ["smart", "long"]
    assert slots["OLLAMA_PRIVATE_MODEL"]["provider"] == "ollama"


def test_models_yaml_order_is_a_priority_not_a_lottery(tmp_path):
    v = vault(tmp_path)
    v.add_key("groq", "gsk_firstfirstfirst")
    v.add_key("cerebras", "csk-aaaaaaaaaaaaaaaaaaaaaaaa")
    v.set_model("GROQ_FAST_MODEL", "llama-x")
    v.set_model("CEREBRAS_FAST_MODEL", "qwen-y")
    models, _ = build_model_list({"roles": {"fast": [
        {"model": "groq/env:GROQ_FAST_MODEL", "api_key": "env:GROQ_API_KEY"},
        {"model": "nvidia_nim/env:NIM_FAST", "api_key": "env:NVIDIA_NIM_API_KEY"},     # not set up: skipped
        {"model": "cerebras/env:CEREBRAS_FAST_MODEL", "api_key": "env:CEREBRAS_API_KEY"}]}}, v)
    assert [(m["litellm_params"]["model"], m["litellm_params"]["order"]) for m in models] == [("groq/llama-x", 1), ("cerebras/qwen-y", 2)]


async def test_router_uses_the_first_model_and_falls_to_the_next():
    from litellm import Router

    def router(first):
        return Router(model_list=[
            {"model_name": "fast", "litellm_params": {"model": "openai/a", "api_key": "x", "mock_response": first, "order": 1}},
            {"model_name": "fast", "litellm_params": {"model": "openai/b", "api_key": "x", "mock_response": "B", "order": 2}}],
            num_retries=0)
    msgs = [{"role": "user", "content": "hi"}]
    r = router("A")
    assert {(await r.acompletion(model="fast", messages=msgs)).choices[0].message.content for _ in range(8)} == {"A"}
    assert (await router(Exception("down")).acompletion(model="fast", messages=msgs)).choices[0].message.content == "B"
