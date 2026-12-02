from __future__ import annotations

import argparse
import json
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import Any

from tabulate import tabulate

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config
from memory_store import estimate_tokens


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


def load_conversations(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))


def recall_points(answer: str, expected: list[str]) -> float:
    if not expected:
        return 0.0
    normalized_answer = unicodedata.normalize("NFC", answer).casefold()
    matches = sum(unicodedata.normalize("NFC", value).casefold() in normalized_answer for value in expected)
    if matches == len(expected):
        return 1.0
    return 0.5 if matches else 0.0


def heuristic_quality(answer: str, expected: list[str]) -> float:
    """Award up to four points for recall and one for a short, nonempty reply."""
    return 4 * recall_points(answer, expected) + int(0 < estimate_tokens(answer) <= 80)


def run_agent_benchmark(agent_name: str, agent, conversations: list[dict[str, Any]], config) -> BenchmarkRow:
    users = {conversation["user_id"] for conversation in conversations}
    initial_bytes = sum(agent.memory_file_size(user) for user in users)
    threads = []
    recall_scores = []
    quality_scores = []
    for index, conversation in enumerate(conversations):
        user = conversation["user_id"]
        training_thread = f"training-{index}"
        threads.append(training_thread)
        for message in conversation["turns"]:
            agent.reply(user, training_thread, message)

        for question_index, item in enumerate(conversation["recall_questions"]):
            recall_thread = f"recall-{index}-{question_index}"
            threads.append(recall_thread)
            answer = agent.reply(user, recall_thread, item["question"])["response"]
            expected = item["expected_contains"]
            recall_scores.append(recall_points(answer, expected))
            quality_scores.append(heuristic_quality(answer, expected))

    return BenchmarkRow(
        agent_name=agent_name,
        agent_tokens_only=sum(agent.token_usage(thread) for thread in threads),
        prompt_tokens_processed=sum(agent.prompt_token_usage(thread) for thread in threads),
        recall_score=mean(recall_scores) if recall_scores else 0.0,
        response_quality=mean(quality_scores) if quality_scores else 0.0,
        memory_growth_bytes=sum(agent.memory_file_size(user) for user in users) - initial_bytes,
        compactions=sum(agent.compaction_count(thread) for thread in threads),
    )


def format_rows(rows: list[BenchmarkRow]) -> str:
    headers = [
        "Agent", "Agent tokens only", "Prompt tokens processed", "Cross-session recall",
        "Response quality", "Memory growth (bytes)", "Compactions",
    ]
    table_rows = [
        [
            row.agent_name, row.agent_tokens_only, row.prompt_tokens_processed,
            row.recall_score, row.response_quality, row.memory_growth_bytes, row.compactions,
        ]
        for row in rows
    ]
    return tabulate(table_rows, headers=headers, tablefmt="github", floatfmt=".3f")


def main() -> None:
    config = load_config(Path(__file__).resolve().parents[2])
    suites = (
        ("Standard benchmark", "conversations.json"),
        ("Long-context stress benchmark", "advanced_long_context.json"),
    )
    implementations = (("Baseline", BaselineAgent), ("Advanced", AdvancedAgent))
    for index, (title, filename) in enumerate(suites):
        conversations = load_conversations(config.data_dir / filename)
        with TemporaryDirectory(prefix="day18-memory-") as state_dir:
            rows = []
            for name, agent_class in implementations:
                agent_config = replace(config, state_dir=Path(state_dir) / name)
                agent = agent_class(agent_config, force_offline=True)
                rows.append(run_agent_benchmark(name, agent, conversations, agent_config))
        if index:
            print()
        print(title)
        print(format_rows(rows))


def live_demo() -> None:
    """Compare offline and configured live recall using only synthetic data."""
    config = load_config(Path(__file__).resolve().parents[2])
    if not config.live_mode:
        raise SystemExit("Configure an LLM provider and disable LAB_FORCE_OFFLINE to run the live demo.")

    user = "synthetic-demo"
    learned = "Tôi tên là Hải Yến."
    question = "Bạn có nhớ mình tên gì không? Hãy trả lời thật ngắn."
    print(f"Live comparison ({config.model.provider}/{config.model.model_name})")
    with TemporaryDirectory(prefix="day18-live-") as state_dir:
        for agent_class in (BaselineAgent, AdvancedAgent):
            for mode in ("offline", "live"):
                agent_config = replace(config, state_dir=Path(state_dir) / agent_class.__name__ / mode)
                agent = agent_class(agent_config, force_offline=mode == "offline")
                learning = agent.reply(user, "learn", learned)
                recall = agent.reply(user, "fresh", question)
                score = recall_points(recall["response"], ["Hải Yến"])
                estimated = agent.prompt_token_usage("learn") + agent.prompt_token_usage("fresh")
                reported = [item.get("provider_input_tokens") for item in (learning, recall)]
                input_tokens = sum(reported) if all(value is not None for value in reported) else "n/a"
                print(f"{agent_class.__name__} / {recall['mode']}")
                print(f"  recall={score:.1f}, estimated_prompt_tokens={estimated}, provider_input_tokens={input_tokens}")
                print(f"  reply={recall['response']!r}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the Day18 memory comparison.")
    parser.add_argument("--live-demo", action="store_true", help="Compare both modes with the configured chat provider.")
    if parser.parse_args().live_demo:
        live_demo()
    else:
        main()
