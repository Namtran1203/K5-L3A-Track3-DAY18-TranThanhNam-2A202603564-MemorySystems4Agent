from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from config import LabConfig, load_config
from memory_store import (
    CompactMemoryManager,
    UserProfileStore,
    estimate_tokens,
    extract_profile_updates,
    history_facts,
    merge_profile,
    profile_facts,
    recall_response,
    scoped_thread_id,
)


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


class AdvancedAgent:
    """Deterministic agent with recent history, compact summaries and a persistent profile."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            keep_messages=max(1, self.config.compact_keep_messages),
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}
        self._scoped_threads: dict[str, set[str]] = defaultdict(set)
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        return self._reply_offline(user_id, thread_id, message)

    def token_usage(self, thread_id: str) -> int:
        return sum(self.thread_tokens.get(key, 0) for key in self._scoped_threads.get(thread_id, ()))

    def prompt_token_usage(self, thread_id: str) -> int:
        return sum(self.thread_prompt_tokens.get(key, 0) for key in self._scoped_threads.get(thread_id, ()))

    def memory_file_size(self, user_id: str) -> int:
        return self.profile_store.file_size(user_id)

    def compaction_count(self, thread_id: str) -> int:
        return sum(self.compact_memory.compaction_count(key) for key in self._scoped_threads.get(thread_id, ()))

    def _reply_offline(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        profile = self.profile_store.read_text(user_id)
        saved = profile_facts(profile)
        updates = {
            key: value for key, value in extract_profile_updates(message).items()
            if saved.get(key) != value
        }
        if updates:
            self.profile_store.write_text(user_id, merge_profile(profile, updates))

        scoped_id = scoped_thread_id(user_id, thread_id)
        self._scoped_threads[thread_id].add(scoped_id)
        self.compact_memory.append(scoped_id, "user", message)
        prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id)
        response = self._offline_response(user_id, thread_id, message)
        self.compact_memory.append(scoped_id, "assistant", response)
        self.thread_tokens[scoped_id] = self.thread_tokens.get(scoped_id, 0) + estimate_tokens(message) + estimate_tokens(response)
        self.thread_prompt_tokens[scoped_id] = self.thread_prompt_tokens.get(scoped_id, 0) + prompt_tokens
        return {"response": response, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _estimate_prompt_context_tokens(self, user_id: str, thread_id: str) -> int:
        context = self.compact_memory.context(scoped_thread_id(user_id, thread_id))
        return (
            estimate_tokens(self.profile_store.read_text(user_id))
            + estimate_tokens(context["summary"])
            + sum(estimate_tokens(entry["content"]) for entry in context["messages"])
        )

    def _offline_response(self, user_id: str, thread_id: str, message: str) -> str:
        context = self.compact_memory.context(scoped_thread_id(user_id, thread_id))
        facts = profile_facts(context["summary"])
        facts.update(history_facts(context["messages"]))
        # A different thread may have corrected a fact in the shared profile.
        facts.update(profile_facts(self.profile_store.read_text(user_id)))
        return recall_response(message, facts)

    def _maybe_build_langchain_agent(self):
        """Optional live-mode extension point."""
        raise NotImplementedError
