"""LLM providers (Gemini, Typhoon).

Public API:
    generate_turn  – send one turn, get a TurnResult
    generate_json  – one stateless request with a JSON reply
    LLMError       – the error all providers raise
    friendly_error – format an LLMError for the UI
"""

from phra_farang_thai_tutor.llm.base import (
    LLMError,
    friendly_error,
    generate_json,
    generate_turn,
)

__all__ = ["generate_turn", "generate_json", "LLMError", "friendly_error"]
