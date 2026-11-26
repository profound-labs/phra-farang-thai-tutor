"""The Practice tab: conversation settings, the chat and the latest-turn panel.

The handlers are methods of `PracticeHandlers`, which knows nothing about Gradio layout, so
they can be tested with a fake LLM and a temporary `Storage`. `build_practice_tab` lays out
the components and connects them to the handlers.
"""

from __future__ import annotations

import inspect
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from phra_farang_thai_tutor import prompts, settings
from phra_farang_thai_tutor.llm import LLMError, friendly_error, generate_turn
from phra_farang_thai_tutor.session import SessionState, send_text, start_conversation
from phra_farang_thai_tutor.ui.render import (
    render_chat,
    render_keyword_html,
    render_suggestion_html,
)

if TYPE_CHECKING:
    import gradio as gr

    from phra_farang_thai_tutor.config import Config
    from phra_farang_thai_tutor.storage import Storage

NO_KEY_SUFFIX = " (no API key)"

logger = logging.getLogger(__name__)


# --- choices and defaults ------------------------------------------------------------


def provider_choices(config: Config) -> list[tuple[str, str]]:
    """`(label, key)` pairs; a provider without a key is labelled "(no API key)"."""
    return [
        (label if config.keys.get(key) else label + NO_KEY_SUFFIX, key)
        for key, label in settings.PROVIDER_LABELS.items()
    ]


def default_provider(config: Config) -> str:
    """The first provider that has a key, Gemini first. Gemini if none has one."""
    available = config.available_providers()
    return available[0] if available else next(iter(settings.PROVIDER_LABELS))


def model_choices(provider: str) -> list[str]:
    return list(settings.MODELS_BY_PROVIDER.get(provider, []))


def default_model(provider: str) -> str | None:
    models = model_choices(provider)
    return models[0] if models else None


def conversation_type_choices(storage: Storage) -> list[tuple[str, int]]:
    """`(name, id)` pairs for the conversation-type dropdown, built-ins first."""
    return [(t["name"], t["id"]) for t in storage.list_conversation_types()]


def _default_choice(choices: list[tuple[str, Any]], preferred: Any) -> Any:
    values = [value for _, value in choices]
    if preferred in values:
        return preferred
    return values[0] if values else None


# --- handlers ------------------------------------------------------------------------


@dataclass
class TurnOutput:
    """What a conversation handler returns to the UI. `error` is empty on success."""

    state: SessionState
    chat: list[dict[str, str]]
    text: str
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


class PracticeHandlers:
    """The Practice tab's logic, free of Gradio components.

    Errors are returned as text, for the UI's error panel, and logged.
    """

    def __init__(self, config: Config, storage: Storage, llm: Any = generate_turn):
        self.config = config
        self.storage = storage
        self.llm = llm

    # -- provider and model --

    def has_key(self, provider: str) -> bool:
        return bool(self.config.keys.get(provider))

    def other_provider_available(self, provider: str) -> bool:
        return any(p != provider for p in self.config.available_providers())

    def no_key_message(self, provider: str) -> str:
        label = settings.PROVIDER_LABELS.get(provider, provider)
        return (
            f"{label} has no API key. Locally, set it in the environment or a .env file; "
            "on Colab, add it as a secret with notebook access turned on, then restart the app."
        )

    def select_provider(
        self, provider: str, previous: str
    ) -> tuple[str, list[str], str | None, str]:
        """Returns `(provider, models, model, error)`. A provider without a key is refused."""
        error = ""
        if not self.has_key(provider) and provider != previous:
            error = self.no_key_message(provider)
            provider = previous
        return provider, model_choices(provider), default_model(provider), error

    # -- conversation --

    def _llm_error(self, err: LLMError, provider: str) -> str:
        logger.warning("LLM error (%s, %s): %s", provider, err.kind, err.user_message)
        return friendly_error(err, self.other_provider_available(provider))

    def new_conversation(
        self,
        conv_type_id: int | None,
        partner: str,
        level: str,
        provider: str,
        model: str,
        state: SessionState | None,
        show_rom: bool = True,
        show_en: bool = True,
        text: str = "",
    ) -> TurnOutput:
        """Start a new conversation; the AI speaks first. On failure the old one stays."""
        current = state or SessionState()

        def unchanged(error: str) -> TurnOutput:
            return TurnOutput(current, render_chat(current.turns, show_rom, show_en), text, error)

        if not self.has_key(provider):
            return unchanged(self.no_key_message(provider))
        conv_type = self.storage.get_conversation_type(conv_type_id) if conv_type_id else None
        if conv_type is None:
            return unchanged("Choose a conversation type first.")
        try:
            new_state = start_conversation(
                self.storage, conv_type, partner, level, provider, model,
                self.config.keys, llm=self.llm,
            )
        except LLMError as err:
            return unchanged(self._llm_error(err, provider))
        return TurnOutput(new_state, render_chat(new_state.turns, show_rom, show_en), text)

    def send(
        self,
        text: str,
        state: SessionState | None,
        provider: str,
        model: str,
        show_rom: bool = True,
        show_en: bool = True,
    ) -> TurnOutput:
        """Send a typed message. The input text is kept unless the send succeeded.

        An empty message does nothing: the output keeps the state and has no error.
        """
        current = state or SessionState()

        def kept(error: str = "") -> TurnOutput:
            return TurnOutput(current, render_chat(current.turns, show_rom, show_en), text, error)

        if not (text or "").strip():
            return kept()
        if current.conversation_id is None:
            return kept("Click “New conversation” first.")
        if not self.has_key(provider):
            return kept(self.no_key_message(provider))
        try:
            current = send_text(
                current, self.storage, text, provider, model, self.config.keys, llm=self.llm
            )
        except LLMError as err:
            return kept(self._llm_error(err, provider))
        return TurnOutput(current, render_chat(current.turns, show_rom, show_en), "")


# --- layout --------------------------------------------------------------------------


@dataclass
class PracticeTab:
    """The components other tabs need (e.g. History's “Continue”)."""

    state: Any
    version: Any
    chatbot: Any
    text: Any
    conv_type: Any
    partner: Any
    level: Any
    provider: Any
    model: Any
    show_rom: Any
    show_en: Any
    handlers: PracticeHandlers


def _chatbot_kwargs(gr_module: Any) -> dict[str, Any]:
    """Gradio 5 needs `type="messages"`; Gradio 6 only has the messages format."""
    params = inspect.signature(gr_module.Chatbot.__init__).parameters
    return {"type": "messages"} if "type" in params else {}


def _copy_button_kwargs(gr_module: Any) -> dict[str, Any]:
    """A copy button on a Textbox: `buttons=["copy"]` in Gradio 6, `show_copy_button` in 5."""
    params = inspect.signature(gr_module.Textbox.__init__).parameters
    if "buttons" in params:
        return {"buttons": ["copy"]}
    return {"show_copy_button": True} if "show_copy_button" in params else {}


def default_conversation_type(type_choices: list[tuple[str, int]]) -> int | None:
    """The id of `settings.DEFAULT_CONVERSATION_TYPE`, or the first type."""
    by_name = dict(type_choices)
    return _default_choice(type_choices, by_name.get(settings.DEFAULT_CONVERSATION_TYPE))


def build_practice_tab(config: Config, storage: Storage) -> PracticeTab:
    """Lay out the Practice tab inside the current `gr.Tab` and connect its events."""
    import gradio as gr

    handlers = PracticeHandlers(config, storage)

    provider0 = default_provider(config)
    type_choices = conversation_type_choices(storage)
    partner_choices = prompts.partner_choices()
    level_choices = prompts.level_choices()

    state = gr.State(SessionState())
    # Bumped after every change to the conversation, so the latest-turn panel re-renders.
    version = gr.State(0)
    previous_provider = gr.State(provider0)

    with gr.Row(equal_height=False):
        with gr.Column(scale=1, min_width=240, elem_classes=["practice-settings"]):
            provider = gr.Dropdown(
                provider_choices(config), value=provider0, label="LLM provider"
            )
            model = gr.Dropdown(
                model_choices(provider0), value=default_model(provider0), label="Model"
            )
            conv_type = gr.Dropdown(
                type_choices,
                value=default_conversation_type(type_choices),
                label="Conversation type",
            )
            partner = gr.Dropdown(
                partner_choices,
                value=_default_choice(partner_choices, settings.DEFAULT_PARTNER),
                label="Conversation partner",
            )
            level = gr.Dropdown(
                level_choices,
                value=_default_choice(level_choices, settings.DEFAULT_LEVEL),
                label="Level",
            )
            show_rom = gr.Checkbox(value=True, label="Show romanisation")
            show_en = gr.Checkbox(value=True, label="Show English")

        with gr.Column(scale=3, min_width=320):
            chatbot = gr.Chatbot(
                label="Conversation",
                height=480,
                elem_classes=["practice-chat"],
                placeholder="Choose the settings and click **New conversation**. "
                "The AI will speak first.",
                **_chatbot_kwargs(gr),
            )
            # Errors stay here until closed, so they can be read and copied.
            with gr.Group(visible=False, elem_classes=["error-panel"]) as error_panel:
                error_box = gr.Textbox(
                    label="Error",
                    interactive=False,
                    lines=2,
                    max_lines=12,
                    **_copy_button_kwargs(gr),
                )
                close_error_btn = gr.Button("Close", size="sm")
            with gr.Row(equal_height=True):
                text = gr.Textbox(
                    show_label=False,
                    placeholder="Type in Thai, English or romanised Thai…",
                    lines=1,
                    max_lines=4,
                    scale=5,
                    min_width=200,
                )
                send_btn = gr.Button("Send", variant="primary", scale=1, min_width=80)
            new_btn = gr.Button("New conversation")

            with gr.Column(elem_classes=["latest-turn"]):

                @gr.render(inputs=[state, version, show_rom, show_en])
                def latest_turn_panel(
                    session: SessionState, _version: int, rom: bool, en: bool
                ) -> None:
                    result = session.last_turn if session else None
                    if result is None:
                        return
                    if result.suggested_replies:
                        gr.Markdown("**Suggested replies** (click to use)")
                        for suggestion in result.suggested_replies:
                            with gr.Row(elem_classes=["suggestion-row"], equal_height=True):
                                btn = gr.Button(
                                    suggestion.thai,
                                    size="sm",
                                    scale=0,
                                    min_width=120,
                                    elem_classes=["thai-button"],
                                )
                                gr.HTML(render_suggestion_html(suggestion, rom, en))
                            btn.click(
                                lambda t=suggestion.thai: t, outputs=[text], queue=False
                            )
                    if result.keywords:
                        gr.Markdown("**Keywords**")
                        for keyword in result.keywords:
                            with gr.Row(elem_classes=["keyword-row"], equal_height=True):
                                gr.HTML(render_keyword_html(keyword, rom, en))
                                # Saving to the vocabulary bank is connected with the
                                # Vocabulary tab.
                                gr.Button(
                                    "Save", size="sm", scale=0, min_width=70,
                                    interactive=False,
                                )

    # -- events --

    def show_error(error: str) -> tuple[Any, Any]:
        """Updates for `[error_panel, error_box]`. Without an error, leave them as they are,
        so an earlier error stays until the user closes it."""
        if not error:
            return gr.update(), gr.update()
        return gr.update(visible=True), gr.update(value=error)

    error_outputs = [error_panel, error_box]

    close_error_btn.click(
        lambda: (gr.update(visible=False), gr.update(value="")),
        outputs=error_outputs,
        queue=False,
    )

    def on_provider(new: str, previous: str):
        chosen, models, model_value, error = handlers.select_provider(new, previous)
        return (
            gr.update(value=chosen),
            gr.update(choices=models, value=model_value),
            chosen,
            *show_error(error),
        )

    provider.input(
        on_provider,
        inputs=[provider, previous_provider],
        outputs=[provider, model, previous_provider, *error_outputs],
        queue=False,
    )

    def on_new(type_id, partner_key, level_key, prov, mdl, session, ver, rom, en, txt):
        out = handlers.new_conversation(
            type_id, partner_key, level_key, prov, mdl, session, rom, en, txt
        )
        return out.state, out.chat, out.text, ver + 1, *show_error(out.error)

    new_btn.click(
        on_new,
        inputs=[conv_type, partner, level, provider, model, state, version, show_rom,
                show_en, text],
        outputs=[state, chatbot, text, version, *error_outputs],
    )

    def on_send(txt, session, prov, mdl, ver, rom, en):
        out = handlers.send(txt, session, prov, mdl, rom, en)
        return out.state, out.chat, out.text, ver + 1, *show_error(out.error)

    send_inputs = [text, state, provider, model, version, show_rom, show_en]
    send_outputs = [state, chatbot, text, version, *error_outputs]
    send_btn.click(on_send, inputs=send_inputs, outputs=send_outputs)
    text.submit(on_send, inputs=send_inputs, outputs=send_outputs)

    def on_toggle(session, rom, en):
        return render_chat(session.turns if session else [], rom, en)

    for toggle in (show_rom, show_en):
        toggle.change(
            on_toggle, inputs=[state, show_rom, show_en], outputs=[chatbot], queue=False
        )

    return PracticeTab(
        state=state, version=version, chatbot=chatbot, text=text, conv_type=conv_type,
        partner=partner, level=level, provider=provider, model=model,
        show_rom=show_rom, show_en=show_en, handlers=handlers,
    )
