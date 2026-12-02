from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile

from config import DEFAULT_CONFIDENCE_THRESHOLD
from vi_text import normalize_text, split_sentences

PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}

_PERSON = r"(?:mình|tôi|tớ|em)"
_FIELD_PATTERNS = {
    "name": (
        rf"{_PERSON}\s+tên(?:\s+là)?\s+",
        rf"tên\s+(?:của\s+)?{_PERSON}\s+là\s+",
    ),
    "location": (
        rf"{_PERSON}\s+(?:(?:hiện(?:\s+tại)?|đang|vẫn|mới)\s+)*(?:chuyển\s+(?:sang|đến|về)\s+)?(?:sống\s+(?:ở|tại)|ở|cư trú\s+tại)\s+",
        r"(?:(?<=,)|^)\s*hiện(?:\s+tại)?\s+(?:đang\s+)?ở\s+",
        r"nơi\s+ở\s+(?:hiện\s+tại\s+)?(?:của\s+(?:mình|tôi|tớ|em)\s+)?là\s+",
    ),
    "profession": (
        rf"{_PERSON}\s+(?:(?:hiện(?:\s+tại)?|đang|vẫn|mới)\s+)*làm\s+(?!(?:việc|ở|tại|cho|trong)\b)(?:nghề\s+|công\s+việc\s+)?",
        r"\bvà\s+(?:hiện\s+tại\s+|đang\s+)?làm\s+(?!(?:việc|ở|tại|cho|trong)\b)",
        r"nghề(?:\s+nghiệp)?\s+(?:(?:hiện\s+tại|của\s+(?:mình|tôi|tớ|em)|thì|vẫn|mới)\s+)*là\s+",
        r"(?:giờ|bây\s+giờ|nay)\s+(?:(?:mình|tôi|tớ|em)\s+)?chuyển\s+sang\s+(?!(?:sống|ở|làm\s+việc|dùng|học)\b)(?:làm\s+)?",
        rf"{_PERSON}\s+(?:vừa\s+)?chuyển\s+sang\s+làm\s+(?!việc\b)",
    ),
    "response_style": (
        rf"{_PERSON}\s+(?:vẫn\s+)?muốn\s+(?:bạn\s+)?(?:style\s+|câu\s+)?trả\s+lời\s+",
        r"(?:^|[,\s])(?:hãy\s+)?trả\s+lời\s+(?=(?:thành|ngắn|gọn|bằng|theo|chi\s+tiết|dễ\s+hiểu)\b)",
        r"style\s+trả\s+lời\s+(?:cũng\s+)?vẫn\s+giữ\s+nguyên:\s*",
        rf"{_PERSON}\s+thích\s+(?:cách|kiểu)\s+trả\s+lời\s+",
    ),
    "interests": (
        rf"{_PERSON}\s+(?:vẫn\s+)?(?:đang\s+)?quan\s+tâm(?:\s+nhiều)?\s+(?:đến|tới)\s+",
        rf"{_PERSON}\s+(?:vẫn\s+)?thích\s+(?!cách\b|kiểu\b|được\b)",
    ),
    "favorite_drink": (
        rf"(?:đồ|thức)\s+uống\s+(?:yêu\s+thích|ưa\s+thích)(?:\s+của\s+{_PERSON})?\s+là\s+",
        rf"{_PERSON}\s+(?:thích|thích\s+nhất)\s+uống\s+",
    ),
    "favorite_food": (
        rf"món\s+ăn\s+(?:yêu\s+thích|ưa\s+thích)(?:\s+của\s+{_PERSON})?\s+là\s+",
        rf"{_PERSON}\s+(?:thích|thích\s+nhất)\s+ăn\s+",
    ),
    "pet": (rf"{_PERSON}\s+(?:đang\s+)?nuôi\s+",),
}
_VALUE_END = {
    "name": r"\s+(?:và|còn|nhưng|hiện|nhé)\b|[,;]",
    "location": (
        r"\s+(?:chứ|nhưng|dù|thay\s+vì|để|từ\s+tuần|vài\s+tháng|trong\s+giai\s+đoạn|"
        r"và\s+(?:đang|làm|mình|tôi))\b|[,;]"
    ),
    "profession": r"\s+(?:chứ|nhưng|thay\s+vì|cho|tại|ở|nữa|nhé|và\s+(?:đang|mình|tôi))\b|[,;]",
    "interests": r"\s+và\s+cách\b|;",
}
_QUESTION_END = re.compile(r"\?|\b(?:phải\s+không|đúng\s+không|được\s+không|không\s+nhỉ)[.!]?\s*$", re.I)
_RECALL_REQUEST = re.compile(
    r"^(?:(?:bạn|hãy|xin)\s+)*(?:nhắc\s+lại|nhớ\s+lại|tóm\s+tắt|kể\s+lại|cho\s+biết)\b",
    re.I,
)
_FIELD_RE = {
    key: re.compile(r"(?<!\w)(?:" + "|".join(patterns) + ")", re.I)
    for key, patterns in _FIELD_PATTERNS.items()
}
_FIELD_NEGATION = re.compile(
    r"(?:\bkhông\s+(?:còn|phải|muốn)|\bchưa|\bđừng|\bví\s+dụ|\bgiả\s+sử|\bnếu|"
    r"\b(?:trước\s+đây|lúc\s+đầu|hồi\s+trước|đã\s+từng))"
    r"[^,;:]*$", re.I,
)
_BAD_START = re.compile(r"^(?:con\s+gì|gì|đâu|ai|đó|đây|kia|sao|không|chưa|và|hoặc)(?:\b|$)", re.I)
_UNCERTAINTY = re.compile(r"\b(?:có\s+lẽ|hình\s+như|không\s+chắc|chưa\s+chắc|nghe\s+nói)\b", re.I)
_JOKE = re.compile(r"\b(?:chỉ\s+là\s+(?:câu\s+)?đùa|nói\s+đùa)\b", re.I)
_TRAVEL_PURPOSE = re.compile(r"\bđể\s+(?:đi\s+)?(?:họp|công\s+tác|du\s+lịch|tham\s+dự)\b", re.I)
_PREFERENCE_CUE = re.compile(r"\b(?:ngắn|gọn|bullet|chi\s+tiết|dễ\s+hiểu|cấu\s+trúc|ví\s+dụ|dài)\b", re.I)
_RECALL_FIELDS = {
    "name": r"\btên\b|\blà\s+ai\b",
    "location": (
        rf"\bnơi\s+(?:{_PERSON}\s+(?:đang\s+)?)?(?:ở|sống)\b"
        r"|\b(?:ở|sống|đến\s+từ)\s+(?:đâu|tại\s+đâu)\b|\b(?:ở|sống\s+ở)\s+.+\s+không\b"
    ),
    "profession": r"\bnghề\b|\blàm\s+(?:công\s+việc\s+)?gì\b|\bcông\s+việc\b",
    "response_style": r"\b(?:style|phong\s+cách)\b|\btrả\s+lời\b.*\b(?:thích|thế\s+nào)\b|\b(?:thích|kiểu)\b.*\btrả\s+lời\b",
    "interests": r"\bmối\s+quan\s+tâm\b|\bsở\s+thích\b|\bquan\s+tâm\b|\bthích\s+gì\b",
    "favorite_drink": r"\b(?:đồ|thức)\s+uống\b|\buống\s+gì\b",
    "favorite_food": r"\bmón\s+ăn\b|\băn\s+gì\b",
    "pet": r"\bthú\s+cưng\b|\bnuôi\s+(?:con\s+)?gì\b",
}
_RECALL_CUE = re.compile(
    r"\?|\b(?:nhắc\s+lại|nhớ\s+lại|tóm\s+tắt|kể\s+lại|cho\s+biết|"
    r"gì\s+nhỉ|ở\s+đâu|là\s+gì|nuôi\s+con\s+gì)\b", re.I,
)
_MARKDOWN_FACT = re.compile(r"^- (\w+): ([^\r\n]+)\r?$", re.M)
_VERIFIED_DATE = re.compile(r"^<!-- verified: (\w+) ([\d-]+) -->\r?$", re.M)
_DECAY_FIELDS = {"location", "profession"}
_NOTE_PREFIX = "- Ghi chú: "
_RESERVED_DIRECTORIES = {
    "con", "prn", "aux", "nul",
    *(f"{prefix}{number}" for prefix in ("com", "lpt") for number in range(10)),
}


def estimate_tokens(text: str) -> int:
    """Approximate one token per four non-padding characters."""
    return (len(text.strip()) + 3) // 4


def scoped_thread_id(user_id: str, thread_id: str) -> str:
    return f"{len(user_id)}:{user_id}{thread_id}"


@dataclass
class UserProfileStore:
    """Store one UTF-8 Markdown profile per user."""

    root_dir: Path

    def path_for(self, user_id: str) -> Path:
        if not re.fullmatch(r"[\w-]+", user_id) or len(user_id.encode("utf-8")) > 100:
            raise ValueError("Invalid profile user ID")
        # Preserve simple names and give all other IDs a disjoint, case-safe encoding.
        direct_name = re.fullmatch(r"[a-z0-9][a-z0-9_-]*", user_id)
        directory = user_id if direct_name and user_id not in _RESERVED_DIRECTORIES else "_" + user_id.encode("utf-8").hex()
        path = self.root_dir.resolve() / directory / "User.md"
        if path.resolve() != path:
            raise ValueError("Profile path redirects to another location")
        return path

    def read_text(self, user_id: str) -> str:
        try:
            return self.path_for(user_id).read_bytes().decode("utf-8")
        except FileNotFoundError:
            return ""

    def write_text(self, user_id: str, content: str) -> Path:
        path = self.path_for(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
            temp_path = Path(temporary.name)
            try:
                temporary.write(content.encode("utf-8"))
                temporary.close()
                temp_path.replace(path)
            finally:
                temporary.close()
                temp_path.unlink(missing_ok=True)
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        content = self.read_text(user_id)
        if not search_text or search_text not in content:
            return False
        self.write_text(user_id, content.replace(search_text, replacement, 1))
        return True

    def file_size(self, user_id: str) -> int:
        try:
            return self.path_for(user_id).stat().st_size
        except FileNotFoundError:
            return 0


def _fact_value(key: str, sentence: str, start: int) -> str:
    value = sentence[start:].strip(" .!?:,\"“”")
    if key in _VALUE_END:
        value = re.split(_VALUE_END[key], value, maxsplit=1, flags=re.I)[0].strip()
    if not value or len(value) > 160 or _BAD_START.match(value):
        return ""
    if key == "location" and re.search(
        r"^(?:quán|văn\s+phòng|chỗ|nhà\s+hàng|khách\s+sạn|sân\s+bay)\b|\b(?:đi\s+họp|công\s+tác|du\s+lịch)\b",
        value, re.I,
    ):
        return ""
    if key == "response_style":
        if not _PREFERENCE_CUE.search(value):
            return ""
        value = re.sub(r"\bngắn\b(?!\s+gọn)", "ngắn gọn", value, flags=re.I)
    return value


def profile_candidates(message: str) -> Iterator[tuple[str, str, float]]:
    """Yield candidate facts and confidence before filtering by the write threshold."""
    for sentence in split_sentences(message):
        if _QUESTION_END.search(sentence) or _RECALL_REQUEST.match(sentence):
            continue
        for key, pattern in _FIELD_RE.items():
            for match in pattern.finditer(sentence):
                before = sentence[:match.start()]
                if _FIELD_NEGATION.search(_UNCERTAINTY.sub("", before)):
                    continue
                after = sentence[match.end():]
                if _JOKE.search(after):
                    continue
                if key == "location" and _TRAVEL_PURPOSE.search(after):
                    continue
                value = _fact_value(key, sentence, match.end())
                if value:
                    yield key, value, 0.4 if _UNCERTAINTY.search(sentence) else 1.0


def extract_profile_updates(message: str) -> dict[str, str]:
    """Recognize affirmative profile statements and prefer later corrections."""
    return {
        key: value for key, value, confidence in profile_candidates(message)
        if confidence >= DEFAULT_CONFIDENCE_THRESHOLD
    }


def profile_facts(text: str) -> dict[str, str]:
    return {key: value for key, value in _MARKDOWN_FACT.findall(text) if key in PROFILE_FIELDS}


def merge_profile(text: str, updates: dict[str, str]) -> str:
    """Refresh known fields while retaining other Markdown in an existing profile."""
    lines = []
    for line in text.splitlines():
        match = _MARKDOWN_FACT.fullmatch(line) or _VERIFIED_DATE.fullmatch(line)
        if match is None or match[1] not in updates:
            lines.append(line)
    if not lines:
        lines = ["# User", ""]
    lines.extend(f"- {key}: {value}" for key, value in updates.items())
    return "\n".join(lines) + "\n"


def refresh_profile(text: str, updates: dict[str, str], today: date, decay_days: int) -> str:
    """Apply accepted facts and expire dated, changeable facts together."""
    saved = profile_facts(text)
    changed = {key: value for key, value in updates.items() if saved.get(key) != value}
    if not decay_days:
        return merge_profile(text, changed) if changed else text

    verified = {}
    for key, stamp in _VERIFIED_DATE.findall(text):
        try:
            verified[key] = date.fromisoformat(stamp)
        except ValueError:
            continue
    refreshed = {
        key for key in _DECAY_FIELDS & updates.keys()
        if key in changed or verified.get(key) != today
    }
    # Give legacy facts a full retention period when decay is first enabled.
    refreshed.update((_DECAY_FIELDS & saved.keys()) - verified.keys())
    expired = {
        key for key in _DECAY_FIELDS - updates.keys()
        if key in verified and (today - verified[key]).days >= decay_days
    }
    if not (changed or refreshed or expired):
        return text

    lines = []
    for line in text.splitlines():
        fact = _MARKDOWN_FACT.fullmatch(line)
        stamp = _VERIFIED_DATE.fullmatch(line)
        if fact and fact[1] in expired:
            continue
        if stamp and stamp[1] in expired | refreshed:
            continue
        lines.append(line)

    updated = merge_profile("\n".join(lines), changed)
    return updated + "".join(f"<!-- verified: {key} {today.isoformat()} -->\n" for key in sorted(refreshed))


def history_facts(messages: list[dict[str, str]]) -> dict[str, str]:
    facts = {}
    for message in messages:
        if message["role"] == "user":
            facts.update(extract_profile_updates(message["content"]))
    return facts


def recall_response(message: str, facts: dict[str, str]) -> str:
    message = normalize_text(message)
    if not _RECALL_CUE.search(message):
        return "Mình đã ghi nhận."
    requested = [key for key, pattern in _RECALL_FIELDS.items() if re.search(pattern, message, re.I)]
    if not requested:
        return "Mình chưa có đủ thông tin để trả lời."
    parts = [f"{PROFILE_FIELDS[key]}: {facts[key]}" for key in requested if key in facts]
    if not parts:
        return "Mình chưa có thông tin này."
    if len(parts) < len(requested):
        parts.append("Mình còn thiếu một số thông tin được hỏi.")
    return "\n".join(parts)


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """Keep current facts and a bounded set of excerpts from older turns."""
    facts = {}
    notes = []
    for entry in messages:
        role, content = entry["role"], entry["content"]
        if role == "summary":
            facts.update(profile_facts(content))
            notes.extend(line[len(_NOTE_PREFIX):] for line in content.splitlines() if line.startswith(_NOTE_PREFIX))
            continue
        if role == "user":
            facts.update(extract_profile_updates(content))
        excerpt = normalize_text(content)
        if len(excerpt) > 88:
            excerpt = excerpt[:88].rstrip() + "…"
        if excerpt and excerpt not in notes:
            notes.append(excerpt)
    fact_lines = [f"- {key}: {value}" for key, value in facts.items()]
    recent_notes = notes[-max_items:] if max_items > 0 else []
    return "\n".join(fact_lines + [f"{_NOTE_PREFIX}{note}" for note in recent_notes])


@dataclass
class CompactMemoryManager:
    threshold_tokens: int
    keep_messages: int
    state: dict[str, dict[str, object]] = field(default_factory=dict)

    def append(self, thread_id: str, role: str, content: str) -> None:
        self.state[thread_id] = self.context_with_message(thread_id, role, content)

    def context_with_message(self, thread_id: str, role: str, content: str) -> dict[str, object]:
        """Preview a turn without changing history if the caller fails to answer."""
        thread = dict(self.context(thread_id))
        messages = [*thread["messages"], {"role": role, "content": content}]
        thread["messages"] = messages
        summary = thread["summary"]
        keep = max(0, self.keep_messages)
        if len(messages) <= keep:
            return thread
        context_tokens = estimate_tokens(summary) + sum(estimate_tokens(item["content"]) for item in messages)
        if context_tokens <= self.threshold_tokens:
            return thread
        split = len(messages) - keep
        old_messages = [{"role": "summary", "content": summary}, *messages[:split]]
        thread["summary"] = summarize_messages(old_messages)
        thread["messages"] = messages[split:]
        thread["compactions"] += 1
        return thread

    def context(self, thread_id: str) -> dict[str, object]:
        return self.state.get(thread_id, {"messages": [], "summary": "", "compactions": 0})

    def compaction_count(self, thread_id: str) -> int:
        return self.context(thread_id)["compactions"]
