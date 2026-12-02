from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest

import agent_advanced
import agent_baseline
from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent


def test_confidence_threshold_controls_persistent_writes(config, tmp_path, monkeypatch):
    monkeypatch.delenv("PROFILE_DECAY_DAYS", raising=False)
    learned = "Tôi sống tại Bến Tre."
    uncertain = "Có lẽ tôi sống tại Cà Mau."
    question = "Bây giờ tôi đang sống ở đâu?"
    for threshold, expected, rejected in ((0.7, "Bến Tre", "Cà Mau"), (0.3, "Cà Mau", "Bến Tre")):
        agent_config = replace(config, state_dir=tmp_path / str(threshold), confidence_threshold=threshold)
        agent = AdvancedAgent(agent_config, force_offline=True)
        agent.reply("demo", "learn", learned)
        agent.reply("demo", "learn", uncertain)
        restarted = AdvancedAgent(agent_config, force_offline=True)
        answer = restarted.reply("demo", "fresh", question)["response"]
        assert expected in answer and rejected not in answer
        assert expected in restarted.profile_store.read_text("demo")
        restarted.reply("demo", "confirm", "Tôi sống tại Vĩnh Long.")
        assert "Vĩnh Long" in restarted.reply("demo", "another", question)["response"]


def test_decay_expires_old_facts_and_refreshes_confirmed_facts(config, tmp_path, monkeypatch):
    today = date(2026, 1, 1)
    monkeypatch.setattr(AdvancedAgent, "_today", lambda self: today)
    monkeypatch.setenv("PROFILE_DECAY_DAYS", "7")
    decaying = AdvancedAgent(config, force_offline=True)
    monkeypatch.setenv("PROFILE_DECAY_DAYS", "0")
    control = AdvancedAgent(replace(config, state_dir=tmp_path / "control"), force_offline=True)
    learned = "Tôi tên là Lam. Tôi sống tại Bến Tre. Tôi làm kỹ sư."
    question = "Tên mình và nơi ở hiện tại là gì? Mình làm nghề gì?"
    for agent in (decaying, control):
        agent.reply("demo", "learn", learned)

    today = date(2026, 1, 7)
    assert "Bến Tre" in decaying.reply("demo", "before-expiry", question)["response"]
    decaying.reply("demo", "confirm", "Tôi làm kỹ sư.")

    today = date(2026, 1, 8)
    monkeypatch.setenv("PROFILE_DECAY_DAYS", "7")
    restarted = AdvancedAgent(config, force_offline=True)
    answer = restarted.reply("demo", "after-expiry", question)["response"]
    assert "Lam" in answer and "kỹ sư" in answer and "Bến Tre" not in answer
    assert "Bến Tre" not in restarted.profile_store.read_text("demo")
    assert "Bến Tre" in control.reply("demo", "after-expiry", question)["response"]
    with_legacy_profile = AdvancedAgent(control.config, force_offline=True)
    assert "Bến Tre" in with_legacy_profile.reply("demo", "enable-decay", question)["response"]
    today = date(2026, 1, 15)
    assert "Bến Tre" not in with_legacy_profile.reply("demo", "legacy-expiry", question)["response"]


@pytest.mark.parametrize(
    ("module", "agent_type", "persistent"),
    [(agent_baseline, BaselineAgent, False), (agent_advanced, AdvancedAgent, True)],
)
def test_live_sends_context_and_only_records_successful_turns(config, monkeypatch, module, agent_type, persistent):
    monkeypatch.delenv("PROFILE_DECAY_DAYS", raising=False)
    config = replace(config, live_mode=True)
    calls = []
    builds = []

    class ChatModel:
        def invoke(self, messages):
            calls.append(messages)
            if messages[-1][1] == "Tôi tên là Minh.":
                raise RuntimeError("test provider failure")
            return SimpleNamespace(content="Đã nhận.", usage_metadata={"input_tokens": 12})

    def build(provider):
        builds.append(provider)
        return ChatModel()

    monkeypatch.setattr(module, "build_chat_model", build)
    offline = agent_type(config, force_offline=True)
    assert offline.reply("demo", "offline", "Xin chào.")["mode"] == "offline"
    assert not builds and not calls

    agent = agent_type(config)
    assert builds == [config.model]
    with pytest.raises(RuntimeError, match="test provider failure"):
        agent.reply("demo", "learn", "Tôi tên là Minh.")
    assert agent.token_usage("learn") == agent.prompt_token_usage("learn") == 0
    assert agent.memory_file_size("demo") == 0

    result = agent.reply("demo", "learn", "Tôi tên là Lam.")
    assert result["mode"] == "live" and result["provider_input_tokens"] == 12
    assert calls[-1][1:] == [("user", "Tôi tên là Lam.")]
    assert agent.prompt_token_usage("learn") == result["prompt_tokens"]
    agent.reply("demo", "fresh", "Mình tên gì?")
    assert ("Lam" in calls[-1][0][1]) == persistent
    assert calls[-1][1:] == [("user", "Mình tên gì?")]
    if persistent:
        long_message = "Bối cảnh thử nén lịch sử cho chế độ live. " * 24
        agent.reply("demo", "learn", long_message)
        summary = calls[-1][0][1].split("Tóm tắt trước đó:", maxsplit=1)[1]
        assert "- name: Lam" in summary
        assert calls[-1][-1] == ("user", long_message)
