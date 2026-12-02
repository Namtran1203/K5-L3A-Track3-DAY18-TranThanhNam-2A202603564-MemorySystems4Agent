from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from config import LabConfig, load_config
from memory_store import estimate_tokens, history_facts, recall_response, scoped_thread_id
from model_provider import build_chat_model, input_tokens_from_usage, message_text

LIVE_SYSTEM_PROMPT = (
    "Hãy trả lời ngắn gọn theo ngôn ngữ của người dùng. "
    "Nếu thiếu thông tin cá nhân được hỏi, hãy nói chưa biết."
)


def live_reply(model, messages: list[dict[str, str]]) -> dict[str, Any]:
    prompt = [(entry["role"], entry["content"]) for entry in messages]
    answer = model.invoke(prompt)
    return {
        "response": message_text(answer),
        "prompt_tokens": sum(estimate_tokens(content) for _, content in prompt),
        "provider_input_tokens": input_tokens_from_usage([answer]),
        "mode": "live",
    }


@dataclass
class SessionState:
    messages: list[dict[str, str]] = field(default_factory=list)
    token_usage: int = 0
    prompt_tokens_processed: int = 0


class BaselineAgent:
    """Agent that reads the full history of the current thread."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.sessions: dict[str, SessionState] = {}
        self._scoped_threads: dict[str, set[str]] = defaultdict(set)
        self.langchain_agent = self._maybe_build_langchain_agent() if self.config.live_mode and not force_offline else None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        scoped_id = scoped_thread_id(user_id, thread_id)
        if self.langchain_agent is None:
            result = self._reply_offline(scoped_id, message)
        else:
            history = self.sessions.get(scoped_id, SessionState()).messages
            prompt = [
                {"role": "system", "content": LIVE_SYSTEM_PROMPT},
                *history,
                {"role": "user", "content": message},
            ]
            result = live_reply(self.langchain_agent, prompt)
            self._record_turn(scoped_id, message, result)
        self._scoped_threads[thread_id].add(scoped_id)
        return result

    def token_usage(self, thread_id: str) -> int:
        return sum(self.sessions[key].token_usage for key in self._scoped_threads.get(thread_id, ()))

    def prompt_token_usage(self, thread_id: str) -> int:
        return sum(self.sessions[key].prompt_tokens_processed for key in self._scoped_threads.get(thread_id, ()))

    def compaction_count(self, thread_id: str) -> int:
        return 0

    def memory_file_size(self, user_id: str) -> int:
        return 0

    def _reply_offline(self, thread_id: str, message: str) -> dict[str, Any]:
        history = self.sessions.get(thread_id, SessionState()).messages
        messages = [*history, {"role": "user", "content": message}]
        result = {
            "response": recall_response(message, history_facts(messages)),
            "prompt_tokens": sum(estimate_tokens(entry["content"]) for entry in messages),
            "mode": "offline",
        }
        self._record_turn(thread_id, message, result)
        return result

    def _record_turn(self, thread_id: str, message: str, result: dict[str, Any]) -> None:
        session = self.sessions.setdefault(thread_id, SessionState())
        session.messages.extend([
            {"role": "user", "content": message},
            {"role": "assistant", "content": result["response"]},
        ])
        session.token_usage += estimate_tokens(message) + estimate_tokens(result["response"])
        session.prompt_tokens_processed += result["prompt_tokens"]

    def _maybe_build_langchain_agent(self):
        return build_chat_model(self.config.model)
