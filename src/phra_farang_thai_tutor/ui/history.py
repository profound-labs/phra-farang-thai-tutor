"""The History tab: past conversations, to read, rename, delete or continue.

`HistoryHandlers` holds the logic without Gradio components, so it can be tested with a
temporary `Storage`. `build_history_tab` lays out the tab. Playing phrases and saving
keywords work as on the Practice tab, with its TTS settings.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

import gradio as gr

from phra_farang_thai_tutor import prompts, settings
from phra_farang_thai_tutor.session import SessionState, load_conversation_state
from phra_farang_thai_tutor.ui.practice import (
    build_error_panel,
    chat_component,
    conv_type_name,
    conversation_type_choices,
    restart_player,
    speed_buttons,
    turn_reply_text,
)
from phra_farang_thai_tutor.ui.render import render_chat

if TYPE_CHECKING:
    from phra_farang_thai_tutor.models import TurnResult
    from phra_farang_thai_tutor.storage import Storage
    from phra_farang_thai_tutor.ui.practice import PracticeTab

# The id is a visible column, so a clicked row is identified even after the table was
# sorted in the browser.
TABLE_HEADERS = ["#", "Title", "Type", "Partner", "Level", "Model", "Last used"]
DELETED_TYPE = "(deleted)"
TURN_PREVIEW_CHARS = 40


def local_time(iso: str) -> str:
    """A stored UTC time as local `YYYY-MM-DD HH:MM`; anything else is returned as it is."""
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return iso or ""


def table_rows(conversations: list[dict[str, Any]]) -> list[list[Any]]:
    partners = {key: label for label, key in prompts.partner_choices()}
    levels = {key: label for label, key in prompts.level_choices()}
    return [
        [
            c["id"],
            c["title"],
            c.get("conversation_type_name") or DELETED_TYPE,
            partners.get(c["partner_role"], c["partner_role"]),
            levels.get(c["level"], c["level"]),
            " / ".join(
                v for v in (settings.PROVIDER_LABELS.get(c["provider"], c["provider"]),
                            c["model"]) if v
            ),
            local_time(c["updated_at"]),
        ]
        for c in conversations
    ]


def row_id(row: Any) -> int | None:
    """The conversation id of a clicked table row (the Dataframe's `row_value`)."""
    try:
        return int(row[0])
    except (IndexError, KeyError, TypeError, ValueError):
        return None


def turn_choices(state: SessionState | None) -> list[tuple[str, int]]:
    """`(label, turn index)` for every reply that has details to show."""
    choices: list[tuple[str, int]] = []
    for index, turn in enumerate(state.turns if state else []):
        result = turn.get("result")
        if turn.get("role") != "assistant" or result is None:
            continue
        preview = result.reply_thai
        if len(preview) > TURN_PREVIEW_CHARS:
            preview = preview[:TURN_PREVIEW_CHARS] + "…"
        choices.append((f"{len(choices) + 1}. {preview}", index))
    return choices


def last_turn_index(state: SessionState | None) -> int | None:
    choices = turn_choices(state)
    return choices[-1][1] if choices else None


def result_at(state: SessionState | None, index: Any) -> TurnResult | None:
    if state is None or not isinstance(index, int) or not 0 <= index < len(state.turns):
        return None
    return state.turns[index].get("result")


class HistoryHandlers:
    """The History tab's logic. Methods return messages instead of raising."""

    def __init__(self, storage: Storage):
        self.storage = storage

    def table(self) -> list[list[Any]]:
        return table_rows(self.storage.list_conversations())

    def open(self, conversation_id: int | None) -> SessionState | None:
        """The stored conversation, or None if there is none with this id."""
        if conversation_id is None:
            return None
        try:
            return load_conversation_state(self.storage, conversation_id)
        except KeyError:
            return None

    def title(self, conversation_id: int | None) -> str:
        row = self.storage.get_conversation(conversation_id) if conversation_id else None
        return row["title"] if row else ""

    def rename(self, conversation_id: int | None, title: str) -> tuple[str, str]:
        """Returns `(info, error)`."""
        title = (title or "").strip()
        if conversation_id is None or self.storage.get_conversation(conversation_id) is None:
            return "", "Select a conversation first."
        if not title:
            return "", "The title can't be empty."
        self.storage.update_conversation(conversation_id, title=title)
        return "Renamed ✓", ""

    def delete(self, conversation_id: int | None) -> tuple[str, str]:
        """Returns `(info, error)`."""
        if conversation_id is None or self.storage.get_conversation(conversation_id) is None:
            return "", "Select a conversation first."
        title = self.title(conversation_id)
        self.storage.delete_conversation(conversation_id)
        return f"Deleted “{title}”.", ""

    def type_was_deleted(self, conversation_id: int) -> bool:
        row = self.storage.get_conversation(conversation_id)
        return bool(row) and row.get("conversation_type_name") is None


@dataclass
class HistoryTab:
    refresh: Any  # call as an event handler: `tab.select(**history_tab.refresh)`
    handlers: HistoryHandlers


def _status(info: str = "", error: str = "") -> str:
    return f"⚠ {error}" if error else info


def build_history_tab(storage: Storage, practice: PracticeTab, tabs: Any) -> HistoryTab:
    """Lay out the History tab inside the current `gr.Tab` and connect its events.

    `tabs` is the `gr.Tabs` holding the Practice tab, which “Continue” switches to.
    """
    handlers = HistoryHandlers(storage)

    selected = gr.State(None)  # the id of the open conversation
    viewed = gr.State(None)  # its `SessionState`
    version = gr.State(0)  # bumped to re-render the turn details

    table = gr.Dataframe(
        value=handlers.table(),
        headers=TABLE_HEADERS,
        interactive=False,
        wrap=True,
        elem_classes=["history-table"],
    )
    status = gr.Markdown("Click a conversation to open it.")

    with gr.Column(visible=False) as details:
        with gr.Row(equal_height=True):
            title = gr.Textbox(label="Title", scale=4, min_width=200)
            rename_btn = gr.Button("Rename", scale=0, min_width=100)
        with gr.Row():
            continue_btn = gr.Button("Continue", variant="primary", min_width=100)
            delete_btn = gr.Button("Delete", variant="stop", min_width=80)
            confirm_btn = gr.Button(
                "Confirm delete", variant="stop", visible=False, min_width=80
            )
            cancel_btn = gr.Button("Cancel", visible=False, min_width=80)
        with gr.Row(equal_height=False):
            with gr.Column(scale=3, min_width=320):
                chatbot = chat_component("Past conversation", height=520)
            with gr.Column(scale=2, min_width=280, elem_classes=["latest-turn"]):
                player = gr.Audio(label="Now playing", interactive=False, autoplay=True)
                practice.generate_speed()
                speed_buttons()
                errors = build_error_panel()
                turn = gr.Dropdown(
                    [], value=None, label="Reply to show (or click it in the conversation)"
                )

                @gr.render(
                    inputs=[viewed, turn, version, practice.show_rom, practice.show_en]
                )
                def turn_details(
                    session: SessionState | None, index: Any, _version: int,
                    rom: bool, en: bool,
                ) -> None:
                    result = result_at(session, index)
                    if result is not None:
                        practice.turn_panel(
                            result, rom, en, conv_type_name(session), player, errors
                        )

    tts_inputs = [practice.tts_model, practice.voice, practice.speed]
    toggles = [practice.show_rom, practice.show_en]
    hide_confirm = (gr.update(visible=False), gr.update(visible=False))
    view_outputs = [
        selected, viewed, details, title, chatbot, turn, version, confirm_btn, cancel_btn,
    ]

    def view(conversation_id, ver, rom, en, turn_index=None):
        """Updates for `view_outputs`; closes the view if the conversation is gone."""
        session = handlers.open(conversation_id)
        if session is None:
            return (
                None, None, gr.update(visible=False), "", [],
                gr.update(choices=[], value=None), ver + 1, *hide_confirm,
            )
        choices = turn_choices(session)
        if turn_index not in [v for _, v in choices]:
            turn_index = last_turn_index(session)
        return (
            conversation_id, session, gr.update(visible=True),
            handlers.title(conversation_id), render_chat(session.turns, rom, en),
            gr.update(choices=choices, value=turn_index), ver + 1, *hide_confirm,
        )

    def on_select(ver, rom, en, evt: gr.SelectData):
        return *view(row_id(evt.row_value), ver, rom, en), ""

    table.select(
        on_select, inputs=[version, *toggles], outputs=[*view_outputs, status], queue=False
    )

    def refresh(conversation_id, turn_index, ver, rom, en):
        """The list, and the open conversation, which may have been continued since."""
        return handlers.table(), *view(conversation_id, ver, rom, en, turn_index)

    refresh_event = {
        "fn": refresh,
        "inputs": [selected, turn, version, *toggles],
        "outputs": [table, *view_outputs],
        "queue": False,
    }

    def on_toggle(session, rom, en):
        return render_chat(session.turns if session else [], rom, en)

    for toggle in toggles:
        toggle.change(on_toggle, inputs=[viewed, *toggles], outputs=[chatbot], queue=False)

    def on_rename(conversation_id, new_title):
        info, error = handlers.rename(conversation_id, new_title)
        shown = handlers.title(conversation_id) if info else new_title
        return handlers.table(), shown, _status(info, error)

    for event in (rename_btn.click, title.submit):
        event(on_rename, inputs=[selected, title], outputs=[table, title, status])

    delete_btn.click(
        lambda: (
            gr.update(visible=True), gr.update(visible=True),
            "Delete this conversation? Click “Confirm delete”.",
        ),
        outputs=[confirm_btn, cancel_btn, status],
        queue=False,
    )
    cancel_btn.click(
        lambda: (*hide_confirm, ""), outputs=[confirm_btn, cancel_btn, status], queue=False
    )

    def on_confirm(conversation_id, ver, rom, en):
        info, error = handlers.delete(conversation_id)
        return handlers.table(), *view(None, ver, rom, en), _status(info, error)

    confirm_btn.click(
        on_confirm,
        inputs=[selected, version, *toggles],
        outputs=[table, *view_outputs, status],
    )

    def on_continue(conversation_id, practice_version, rom, en):
        session = handlers.open(conversation_id)
        if session is None:
            return (*(gr.update(),) * 6, practice_version,
                    _status(error="That conversation no longer exists."))
        type_id = session.conv_type.get("id")
        chosen = {"partner": session.partner, "level": session.level}
        if type_id is not None:
            chosen["conv_type"] = type_id
        practice.handlers.save_preferences(chosen)
        if handlers.type_was_deleted(conversation_id):
            gr.Warning(
                "This conversation's type was deleted; it continues as "
                f"“{conv_type_name(session)}”."
            )
        type_update = gr.update()
        if type_id is not None:
            type_update = gr.update(choices=conversation_type_choices(storage), value=type_id)
        return (
            gr.Tabs(selected="practice"),
            session,
            render_chat(session.turns, rom, en),
            type_update,
            gr.update(value=session.partner),
            gr.update(value=session.level),
            practice_version + 1,
            "",
        )

    continue_btn.click(
        on_continue,
        inputs=[selected, practice.version, *toggles],
        outputs=[
            tabs, practice.state, practice.chatbot, practice.conv_type, practice.partner,
            practice.level, practice.version, status,
        ],
    )

    def on_chat_select(session, model, voice_value, speed_value, evt: gr.SelectData):
        """Click a reply to show its details and hear it."""
        turns = session.turns if session else []
        index = evt.index[0] if isinstance(evt.index, (list, tuple)) else evt.index
        text = turn_reply_text(turns, index)
        if not text:
            return gr.update(), gr.update(), gr.update(), gr.update()
        shown = index if result_at(session, index) is not None else gr.update()
        return shown, *practice.play(text, model, voice_value, speed_value)

    chatbot.select(
        restart_player(on_chat_select, index=1), inputs=[viewed, *tts_inputs], outputs=[turn, player, *errors]
    )

    def on_play_message(session, model, voice_value, speed_value, evt: gr.LikeData):
        """The ▶ button on a message."""
        text = turn_reply_text(session.turns if session else [], evt.index)
        return practice.play(text, model, voice_value, speed_value)

    chatbot.like(restart_player(on_play_message), inputs=[viewed, *tts_inputs], outputs=[player, *errors])

    return HistoryTab(refresh=refresh_event, handlers=handlers)
