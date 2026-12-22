"""Context budget for the ReAct loop.

A local model has a fixed context window (8192 tokens for the 14B model on a 12 GB GPU). When a
prompt is longer, Ollama silently drops tokens from the front of the prompt (system prompt and
task included). To avoid that, the agent keeps every prompt under an explicit token budget:

1. the system prompt, the task message (first user message) and all short assistant/user turns
   are always kept;
2. older tool observations are replaced, oldest first, by a one-line note
   ``[observation shortened: N lines]``;
3. only if that is not enough, the latest observations are treated the same way, except the
   very last one, which is cut to the lines that still fit.

Token counts are estimated from characters (``chars_per_token``), set conservatively low for
log text so the estimate errs on the long side.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from rca_agent.llm.base import Message

OBS_PREFIX = "Observation from "
SHORT_MARK = "[observation shortened:"
CUT_MARK = "[observation cut to fit context:"
MSG_OVERHEAD_TOKENS = 4  # role markers etc. per message


@dataclass
class BudgetResult:
    messages: list[Message]
    shortened: int
    cut: bool
    tokens_before: int
    tokens_after: int


def estimate_prompt_tokens(system: str, messages: list[Message], chars_per_token: float) -> int:
    chars = len(system) + sum(len(m["content"]) for m in messages)
    return math.ceil(chars / chars_per_token) + MSG_OVERHEAD_TOKENS * (len(messages) + 1)


def _is_full_observation(i: int, m: Message) -> bool:
    c = m["content"]
    return (i > 0 and m["role"] == "user" and c.startswith(OBS_PREFIX)
            and SHORT_MARK not in c and CUT_MARK not in c)


def _header(content: str) -> str:
    return content.split("\n", 1)[0]  # "Observation from <tool>:"


def _shorten(content: str) -> str:
    n = content.count("\n")  # body lines after the header line
    return f"{_header(content)} {SHORT_MARK} {n} lines]"


def _cut(content: str, max_chars: int) -> str:
    header, _, body = content.partition("\n")
    lines = body.split("\n")
    kept: list[str] = []
    used = len(header) + 80  # room for header and note
    for line in lines:
        if used + len(line) + 1 > max_chars:
            break
        kept.append(line)
        used += len(line) + 1
    note = f"{CUT_MARK} kept {len(kept)} of {len(lines)} lines]"
    return "\n".join([header, *kept, note])


def fit_to_budget(system: str, messages: list[Message], budget_tokens: int,
                  chars_per_token: float = 2.5, keep_recent: int = 2) -> BudgetResult:
    """Return messages whose estimated prompt size is within ``budget_tokens``."""
    msgs = [Message(role=m["role"], content=m["content"]) for m in messages]
    before = estimate_prompt_tokens(system, msgs, chars_per_token)
    if before <= budget_tokens:
        return BudgetResult(msgs, 0, False, before, before)

    def size() -> int:
        return estimate_prompt_tokens(system, msgs, chars_per_token)

    obs = [i for i, m in enumerate(msgs) if _is_full_observation(i, m)]
    old, recent = obs[:-keep_recent] if keep_recent else obs, obs[-keep_recent:] if keep_recent else []
    shortened = 0
    for i in old:
        if size() <= budget_tokens:
            break
        msgs[i] = Message(role="user", content=_shorten(msgs[i]["content"]))
        shortened += 1
    cut = False
    for j, i in enumerate(recent):
        if size() <= budget_tokens:
            break
        if j == len(recent) - 1:  # latest observation: keep as many lines as fit
            others = size() - math.ceil(len(msgs[i]["content"]) / chars_per_token)
            room = max(0, int((budget_tokens - others) * chars_per_token))
            new = _cut(msgs[i]["content"], room)
            if len(new) < len(msgs[i]["content"]):  # a tiny observation is left as it is
                msgs[i] = Message(role="user", content=new)
                cut = True
        else:
            msgs[i] = Message(role="user", content=_shorten(msgs[i]["content"]))
            shortened += 1
    return BudgetResult(msgs, shortened, cut, before, size())
