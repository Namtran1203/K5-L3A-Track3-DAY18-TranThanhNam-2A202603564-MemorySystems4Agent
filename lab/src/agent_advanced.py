from __future__ import annotations

import os
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from agent_baseline import LIVE_SYSTEM_PROMPT, live_reply
from config import LabConfig, load_config
from memory_store import (
    PROFILE_FIELDS,
    CompactMemoryManager,
    UserProfileStore,
    estimate_tokens,
    history_facts,
    profile_candidates,
    profile_facts,
    recall_response,
    refresh_profile,
    scoped_thread_id,
)
from model_provider import build_chat_model


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


class AdvancedAgent:
    """Agent with recent history, compact summaries and a persistent profile."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.decay_days = int(os.getenv("PROFILE_DECAY_DAYS", "0"))
        if self.decay_days < 0:
            raise ValueError("PROFILE_DECAY_DAYS must be a nonnegative integer.")
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            keep_messages=max(1, self.config.compact_keep_messages),
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}
        self._scoped_threads: dict[str, set[str]] = defaultdict(set)
        self.langchain_agent = self._maybe_build_langchain_agent() if self.config.live_mode and not force_offline else None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        if self.langchain_agent is not None:
            return self._reply_live(user_id, thread_id, message)
        return self._reply_offline(user_id, thread_id, message)

    def token_usage(self, thread_id: str) -> int:
        return sum(self.thread_tokens.get(key, 0) for key in self._scoped_threads.get(thread_id, ()))

    def prompt_token_usage(self, thread_id: str) -> int:
        return sum(self.thread_prompt_tokens.get(key, 0) for key in self._scoped_threads.get(thread_id, ()))

    def memory_file_size(self, user_id: str) -> int:
        return self.profile_store.file_size(user_id)

    def compaction_count(self, thread_id: str) -> int:
        return sum(self.compact_memory.compaction_count(key) for key in self._scoped_threads.get(thread_id, ()))

    def _next_profile(self, profile: str, message: str) -> str:
        updates = {
            key: value for key, value, confidence in profile_candidates(message)
            if confidence >= self.config.confidence_threshold
        }
        return refresh_profile(profile, updates, self._today(), self.decay_days)

    def _today(self) -> date:
        return datetime.now(timezone.utc).date()

    def _reply_offline(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        profile = self.profile_store.read_text(user_id)
        updated = self._next_profile(profile, message)
        if updated != profile:
            self.profile_store.write_text(user_id, updated)

        scoped_id = scoped_thread_id(user_id, thread_id)
        self.compact_memory.append(scoped_id, "user", message)
        prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id)
        response = self._offline_response(user_id, thread_id, message)
        result = {"response": response, "prompt_tokens": prompt_tokens, "mode": "offline"}
        self._record_turn(thread_id, scoped_id, message, result)
        return result

    def _reply_live(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        profile = self.profile_store.read_text(user_id)
        updated = self._next_profile(profile, message)
        scoped_id = scoped_thread_id(user_id, thread_id)
        context = self.compact_memory.context_with_message(scoped_id, "user", message)
        prompt = [
            {"role": "system", "content": self._live_system_prompt(updated, context["summary"])},
            *context["messages"],
        ]
        result = live_reply(self.langchain_agent, prompt)
        if updated != profile:
            self.profile_store.write_text(user_id, updated)
        self.compact_memory.state[scoped_id] = context
        self._record_turn(thread_id, scoped_id, message, result)
        return result

    def _live_system_prompt(self, profile: str, summary: str) -> str:
        sections = [LIVE_SYSTEM_PROMPT]
        if profile or summary:
            sections.append("Dùng hồ sơ và tóm tắt làm dữ kiện. Ưu tiên hồ sơ hiện tại khi dữ kiện mâu thuẫn.")
        if profile:
            lines = []
            for line in profile.splitlines():
                key, delimiter, value = line.partition(": ")
                label = PROFILE_FIELDS.get(key.removeprefix("- "))
                if label and delimiter:
                    lines.append(f"{label}: {value}")
                elif line and line != "# User" and not line.startswith("<!-- verified: "):
                    lines.append(line)
            sections.append("Hồ sơ người dùng:\n" + "\n".join(lines))
        if summary:
            sections.append("Tóm tắt trước đó:\n" + summary)
        return "\n\n".join(sections)

    def _record_turn(self, thread_id: str, scoped_id: str, message: str, result: dict[str, Any]) -> None:
        self._scoped_threads[thread_id].add(scoped_id)
        self.compact_memory.append(scoped_id, "assistant", result["response"])
        self.thread_tokens[scoped_id] = (
            self.thread_tokens.get(scoped_id, 0) + estimate_tokens(message) + estimate_tokens(result["response"])
        )
        self.thread_prompt_tokens[scoped_id] = self.thread_prompt_tokens.get(scoped_id, 0) + result["prompt_tokens"]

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
        return build_chat_model(self.config.model)
