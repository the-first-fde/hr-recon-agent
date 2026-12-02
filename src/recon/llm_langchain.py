"""Optional Drafter adapter. Imports, credentials and model creation are lazy."""
from __future__ import annotations

from dataclasses import dataclass, field
import logging
import os
from typing import Callable

from recon.drafter import DRAFT_MAX_TOKENS, _draft_model, _STOP_REASONS

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class LangChainDraftClient:
    model: str = field(default_factory=_draft_model)
    chat_factory: Callable | None = field(default=None, repr=False, compare=False)

    def complete(self, system: str, user: str) -> str:
        from langsmith import tracing_context
        from langchain_core.messages import HumanMessage, SystemMessage

        with tracing_context(enabled=False):
            factory = self.chat_factory
            if factory is None:
                from langchain_anthropic import ChatAnthropic
                factory = ChatAnthropic
            chat = factory(model=self.model, max_tokens=DRAFT_MAX_TOKENS,
                           max_retries=0, api_key=os.environ.get("ANTHROPIC_API_KEY"))
            response = chat.invoke([SystemMessage(content=system), HumanMessage(content=user)],
                                   config={"callbacks": []})
        reason = response.response_metadata.get("stop_reason")
        reason = reason if reason in _STOP_REASONS else "other"
        _LOG.info("draft_stop_%s", reason)
        if isinstance(response.content, str):
            return response.content
        return "".join(block["text"] for block in response.content
                       if isinstance(block, dict) and block.get("type") == "text")
