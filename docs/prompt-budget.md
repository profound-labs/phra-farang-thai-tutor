# How the prompt is budgeted

Each request to the LLM has three parts: the **system prompt**, the **history** of the
conversation so far, and the **current user message**. This page explains how big each part
is and which limits apply to it.

## The system prompt

`prompts.build_system_prompt` builds it from the data files in
`src/phra_farang_thai_tutor/data/`, in this order:

| Section | Source | Characters | Tokens (Typhoon 2.5) |
|---|---|---|---|
| Role, monastic register, Vinaya | `prompts/base_rules.md` | 5,060 | ~1,460 |
| The character the AI plays | `prompts/partners.toml` | 540–680 | – |
| The learner's level | `prompts/levels.toml` | 280–390 | – |
| The scenario | `conversation_types.toml`, or a custom type | 510–1,080 | – |
| Romanisation scheme | `prompts/transliteration_rules.md` | 3,139 | 1,305 |
| Reply format (JSON schema and one example) | `prompts/output_format.md` | 3,969 | 1,220 |
| Typhoon only: "Reply with JSON only, no other text." | `prompts.TYPHOON_SUFFIX` | 36 | – |
| **Whole prompt, built-in types** | | **13,900–14,500** | **~4,480–4,660** |

The token counts are the `usage.prompt_tokens` that the Typhoon API reported on
2026-12-03. They average about 3.1 characters per token. The JSON example alone in the
reply format is 703 tokens.

The system prompt is **not trimmed**, for either provider. Every section is needed. Typhoon
has no JSON mode, so it relies on the schema and example to reply in JSON. The romanisation
and tone marks depend on the transliteration table.

## The history

The history is a list of `ChatMessage(role, text)`, built in `session.py`. The messages are
kept short:

- a **user** message is the text the user typed, or the transcript of their speech;
- an **assistant** message is **only `reply_thai`**, not the whole JSON reply. The
  romanisation, translation, corrections, suggestions and keywords are not sent back.

A Thai reply is usually 50–300 characters, so a turn takes a few hundred characters.

### Typhoon

`llm/typhoon.py: trim_history` keeps the **most recent** messages that fit within two
limits from `settings.py`:

| Setting | Value | Meaning |
|---|---|---|
| `TYPHOON_HISTORY_BUDGET_CHARS` | 24,000 | about 8K tokens; each message counts its length + 50 (`MESSAGE_OVERHEAD_CHARS`) |
| `TYPHOON_HISTORY_MAX_MESSAGES` | 40 | about 20 exchanges |

- The budget covers **only the history**. The system prompt and the current message are
  not counted against it.
- The latest message is always kept, however long it is.
- Older messages are dropped whole, from the oldest. They are not summarised.

In practice a whole practice conversation of up to 20 exchanges is sent. After that,
Typhoon sees only the latest 40 messages.

### Gemini

`llm/gemini.py` sends the **whole history**, untrimmed. Gemini 2.5 models have a context
window of about 1M tokens, far more than any practice conversation.

## The reply

- **Typhoon:** `TYPHOON_MAX_TOKENS = 2048`. The API's default is 150, far too short for the
  JSON reply. The example reply in `output_format.md` is about 700 tokens.
- **Gemini:** the SDK's default output limit is used, and the reply is structured output
  (JSON schema).

## A whole Typhoon request

| Part | Tokens |
|---|---|
| System prompt | ~4,400 |
| History | ≤ ~8,000 (usually much less) |
| Current message | < 100 |
| Reply | ≤ 2,048 (usually ~500–900) |
| **Total** | **≤ ~14,500** |

## Why these limits

The Typhoon docs contradict each other:

- the [models page](https://docs.opentyphoon.ai/en/models/) gives `typhoon-v2.5-30b-a3b-instruct`
  a context window of 128K tokens;
- the [tokens page](https://docs.opentyphoon.ai/en/tokens/) says that all models have 8K, and
  the [API reference](https://docs.opentyphoon.ai/en/api-reference/) says that `max_tokens` is
  at most 8192 "shared between prompt and completion".

On the API (2026-12-03), the 8K limit is **not enforced**. A 31,183-token prompt was
answered in 4.6 s, against 1.5 s for a normal 4,500-token prompt, and `max_tokens=12000`
was accepted.

Until then, the app had one 14,000-character budget for the system prompt and the history
together. The system prompt filled almost all of it, so the history was held to its
minimum of 2,000 characters, the latest few turns, and Typhoon forgot the conversation
quickly. Now the history has its own budget.

The history is still capped, although the API would take far more. The Typhoon
[prompting guide](https://docs.opentyphoon.ai/en/prompting/) says the model "performs best
in single-turn exchanges", so a short context is kept, to keep the replies good and the
requests fast.

If Typhoon starts rejecting long requests (a 400 error about context length), lower
`TYPHOON_HISTORY_BUDGET_CHARS` first. Total ≤ 8,192 tokens would leave about 1,700 tokens,
roughly 5,000 characters, for the history.

## Re-measuring

The Typhoon tokenizer is not public. To count tokens, send a request with `max_tokens=1`
and read `response.usage.prompt_tokens`, minus about 14 tokens for an empty request. A
model that is no longer served answers `400 {'detail': 'Model not found'}`.
