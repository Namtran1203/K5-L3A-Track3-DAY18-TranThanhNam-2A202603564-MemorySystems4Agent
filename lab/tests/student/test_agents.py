from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config
from memory_store import CompactMemoryManager, UserProfileStore


def make_config(tmp_path: Path):
    return replace(
        load_config(tmp_path),
        state_dir=tmp_path / "state",
        compact_threshold_tokens=80,
        compact_keep_messages=2,
    )


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    store = UserProfileStore(tmp_path / "profiles")
    assert store.read_text("minh") == ""
    path = store.write_text("minh", "Cần Thơ, Cần Thơ")
    store.write_text("Minh", "Vinh")
    assert path.name == "User.md"
    assert store.edit_text("minh", "Cần Thơ", "Bến Tre")
    assert not store.edit_text("minh", "Hội An", "Hà Nội")
    restarted = UserProfileStore(store.root_dir)
    assert restarted.read_text("minh") == "Bến Tre, Cần Thơ"
    assert restarted.read_text("Minh") == "Vinh"
    assert restarted.file_size("minh") == len("Bến Tre, Cần Thơ".encode("utf-8"))


def test_compact_trigger(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    manager = CompactMemoryManager(config.compact_threshold_tokens, config.compact_keep_messages)
    manager.append("long", "user", "Tôi tên là Hải Yến.")
    messages = [f"Ghi chú {index}. " + ("Thông tin kỹ thuật dài. " * 24) for index in range(8)]
    for message in messages:
        manager.append("long", "user", message)

    context = manager.context("long")
    assert context["compactions"] > 1
    assert "Hải Yến" in context["summary"]
    assert context["messages"] == [{"role": "user", "content": message} for message in messages[-2:]]
    assert manager.context("other") == {"messages": [], "summary": "", "compactions": 0}


def test_cross_session_recall(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    learn = "Tôi tên là Hải Yến. Tôi sống tại Bến Tre. Tôi nuôi một chú mèo."
    question = "Tên mình và nơi ở hiện tại là gì?"
    for agent in (baseline, advanced):
        agent.reply("yen", "learn", learn)
        answer = agent.reply("yen", "learn", question)["response"]
        assert "Hải Yến" in answer and "Bến Tre" in answer

    baseline_answer = baseline.reply("yen", "fresh", question)["response"]
    assert "Hải Yến" not in baseline_answer and "Bến Tre" not in baseline_answer
    assert baseline.memory_file_size("yen") == 0
    restarted = AdvancedAgent(config, force_offline=True)
    advanced_answer = restarted.reply("yen", "fresh", question)["response"]
    assert "Hải Yến" in advanced_answer and "Bến Tre" in advanced_answer
    request = restarted.reply("yen", "pet", "Nhắc lại giúp mình tên và mình nuôi con gì.")["response"]
    assert "Hải Yến" in request and "mèo" in request


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    for index in range(20):
        message = f"Ghi chú số {index}. " + ("Thử nghiệm đo chi phí ngữ cảnh. " * 20)
        for agent in (baseline, advanced):
            agent.reply("reader", "long", message)

    assert advanced.compaction_count("long") > 0
    assert advanced.token_usage("long") == baseline.token_usage("long")
    assert 0 < advanced.prompt_token_usage("long") < baseline.prompt_token_usage("long")


def test_correction_overrides_old_thread_and_isolates_shared_thread_id(tmp_path: Path) -> None:
    agent = AdvancedAgent(make_config(tmp_path), force_offline=True)
    agent.reply("a", "shared", "Tôi sống tại Bến Tre.")
    agent.reply("b", "shared", "Tôi sống tại Tân An.")
    agent.reply("a", "correction", "Bây giờ tôi chuyển đến sống tại Cà Mau.")
    agent.reply("a", "correction", "Tôi sống ở Vinh phải không?")
    agent.reply("a", "correction", "Tôi đang ở Hà Nội để đi họp.")

    question = "Hiện tôi đang sống ở đâu?"
    first = agent.reply("a", "shared", question)["response"]
    second = agent.reply("b", "shared", question)["response"]
    assert "Cà Mau" in first and all(place not in first for place in ("Bến Tre", "Tân An", "Vinh", "Hà Nội"))
    assert "Tân An" in second and "Cà Mau" not in second
