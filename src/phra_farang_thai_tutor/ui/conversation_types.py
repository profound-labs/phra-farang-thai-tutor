"""The Conversation types tab: the user's own scenarios.

`ConversationTypeHandlers` holds the logic without Gradio components, so it can be tested
with a temporary `Storage`. `build_conversation_types_tab` lays out the tab. Built-in types
are read-only and can be copied. A custom type supplies only the scenario; see `prompts.py`
for what is added around it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import gradio as gr

from phra_farang_thai_tutor.ui.practice import (
    conversation_type_choices,
    default_conversation_type,
)

if TYPE_CHECKING:
    from phra_farang_thai_tutor.storage import Storage
    from phra_farang_thai_tutor.ui.practice import PracticeTab

logger = logging.getLogger(__name__)

BUILTIN_MARK = "🔒"
NEW_HEADING = "**New conversation type**"

HELP_TEXT = """\
Describe only the scene: where it is, who you are talking to, what happens. These
placeholders are filled in from the Practice settings:

- `{partner}`: the conversation partner, e.g. “lay supporter”
- `{level}`: the learner's level, e.g. “Beginner”
- `{user_role}`: “a Western bhikkhu (Buddhist monk) learning Thai”

The base rules (including the monastic register), the partner, the level, the
transliteration rules and the reply format are added automatically.
"""


@dataclass
class TypeForm:
    name: str = ""
    description: str = ""
    prompt: str = ""
    is_builtin: bool = False


class ConversationTypeHandlers:
    """The tab's logic. Methods return messages instead of raising."""

    def __init__(self, storage: Storage):
        self.storage = storage

    def choices(self) -> list[tuple[str, int]]:
        """`(label, id)` pairs, built-ins first and marked with a lock."""
        return [
            (f"{BUILTIN_MARK} {t['name']}" if t["is_builtin"] else t["name"], t["id"])
            for t in self.storage.list_conversation_types()
        ]

    def form_for(self, type_id: int | None) -> TypeForm:
        """The form for a type; an empty form if it is gone or None."""
        row = self.storage.get_conversation_type(type_id) if type_id is not None else None
        if row is None:
            return TypeForm()
        return TypeForm(row["name"], row["description"], row["system_prompt"], row["is_builtin"])

    def save(
        self, type_id: int | None, name: str, description: str, prompt: str
    ) -> tuple[int | None, str, str]:
        """Create (`type_id` None) or update. Returns `(id, info, error)`; on failure the
        id is unchanged."""
        name = (name or "").strip()
        description = (description or "").strip()
        prompt = (prompt or "").strip()
        if not name:
            return type_id, "", "Give the conversation type a name."
        if not prompt:
            return type_id, "", "Describe the scenario in the prompt."
        try:
            if type_id is None:
                new_id = self.storage.create_conversation_type(name, description, prompt)
                return new_id, f"Added “{name}” ✓", ""
            self.storage.update_conversation_type(type_id, name, description, prompt)
        except (ValueError, KeyError) as e:
            return type_id, "", str(e.args[0] if e.args else e)
        except Exception as e:
            logger.warning("Saving conversation type failed: %s", e)
            return type_id, "", f"Saving failed: {e}"
        return type_id, f"Saved “{name}” ✓", ""

    def copy_name(self, name: str) -> str:
        """The first free "<name> (copy)", "<name> (copy 2)", ..."""
        candidate, n = f"{name} (copy)", 2
        while self.storage.get_conversation_type_by_name(candidate):
            candidate = f"{name} (copy {n})"
            n += 1
        return candidate

    def copy(self, type_id: int | None) -> tuple[int | None, str, str]:
        """Copy any type to a new custom one. Returns `(id, info, error)`."""
        row = self.storage.get_conversation_type(type_id) if type_id is not None else None
        if row is None:
            return type_id, "", "Select a conversation type to copy."
        name = self.copy_name(row["name"])
        new_id = self.storage.copy_conversation_type(row["id"], name)
        return new_id, f"Copied to “{name}” ✓", ""

    def delete(self, type_id: int | None) -> tuple[str, str]:
        """Returns `(info, error)`."""
        row = self.storage.get_conversation_type(type_id) if type_id is not None else None
        if row is None:
            return "", "Select a conversation type first."
        try:
            self.storage.delete_conversation_type(row["id"])
        except ValueError as e:
            return "", str(e)
        return f"Deleted “{row['name']}”.", ""


@dataclass
class ConversationTypesTab:
    refresh: Any  # call as an event handler: `tab.select(**types_tab.refresh)`
    handlers: ConversationTypeHandlers


def _status(info: str = "", error: str = "") -> str:
    return f"⚠ {error}" if error else info


def build_conversation_types_tab(storage: Storage, practice: PracticeTab) -> ConversationTypesTab:
    """Lay out the tab inside the current `gr.Tab` and connect its events."""
    handlers = ConversationTypeHandlers(storage)

    selected = gr.State(None)  # the id in the form; None for a new type

    with gr.Row(equal_height=False):
        with gr.Column(scale=1, min_width=240):
            type_list = gr.Radio(
                handlers.choices(), value=None, label="Conversation types",
                elem_classes=["type-list"],
            )
            new_btn = gr.Button("New")
        with gr.Column(scale=3, min_width=320):
            heading = gr.Markdown(NEW_HEADING)
            name = gr.Textbox(label="Name")
            description = gr.Textbox(label="Short description")
            prompt = gr.Textbox(
                label="Scenario prompt",
                lines=12,
                max_lines=30,
                placeholder="Scene: a kuti needs repairs. You are the {partner}, …",
            )
            gr.Markdown(HELP_TEXT)
            with gr.Row():
                save_btn = gr.Button("Save", variant="primary", min_width=80)
                copy_btn = gr.Button("Copy", interactive=False, min_width=80)
                delete_btn = gr.Button("Delete", variant="stop", interactive=False, min_width=80)
                confirm_btn = gr.Button(
                    "Confirm delete", variant="stop", visible=False, min_width=80
                )
                cancel_btn = gr.Button("Cancel", visible=False, min_width=80)
            status = gr.Markdown("")

    hide_confirm = (gr.update(visible=False), gr.update(visible=False))
    form_outputs = [
        selected, type_list, heading, name, description, prompt, save_btn, copy_btn,
        delete_btn, confirm_btn, cancel_btn,
    ]

    def show(type_id: int | None):
        """Updates for `form_outputs`: the list and the form of the chosen type."""
        form = handlers.form_for(type_id)
        if not form.name:
            type_id = None
        editable = not form.is_builtin
        if type_id is None:
            title = NEW_HEADING
        elif form.is_builtin:
            title = f"**{BUILTIN_MARK} Built-in:** {form.name} (read-only; copy it to change it)"
        else:
            title = f"**Editing:** {form.name}"
        return (
            type_id,
            gr.update(choices=handlers.choices(), value=type_id),
            title,
            gr.update(value=form.name, interactive=editable),
            gr.update(value=form.description, interactive=editable),
            gr.update(value=form.prompt, interactive=editable),
            gr.update(interactive=editable),
            gr.update(interactive=type_id is not None),
            gr.update(interactive=type_id is not None and editable),
            *hide_confirm,
        )

    def practice_dropdown(current: int | None):
        """The Practice tab's type dropdown after a change; a deleted choice falls back
        to the default (and is saved, so a reload agrees)."""
        choices = conversation_type_choices(storage)
        if current not in [v for _, v in choices]:
            current = default_conversation_type(choices)
            practice.handlers.save_preferences({"conv_type": current})
        return gr.update(choices=choices, value=current)

    type_list.input(
        lambda type_id: (*show(type_id), ""),
        inputs=[type_list],
        outputs=[*form_outputs, status],
        queue=False,
    )
    new_btn.click(lambda: (*show(None), ""), outputs=[*form_outputs, status], queue=False)

    change_outputs = [*form_outputs, status, practice.conv_type]

    def on_save(type_id, name_value, description_value, prompt_value, current):
        new_id, info, error = handlers.save(type_id, name_value, description_value, prompt_value)
        if error:
            # Keep the form as typed.
            return (*(gr.update(),) * len(form_outputs), _status(error=error), gr.update())
        return (*show(new_id), info, practice_dropdown(current))

    save_btn.click(
        on_save,
        inputs=[selected, name, description, prompt, practice.conv_type],
        outputs=change_outputs,
    )

    def on_copy(type_id, current):
        new_id, info, error = handlers.copy(type_id)
        return (*show(new_id), _status(info, error), practice_dropdown(current))

    copy_btn.click(on_copy, inputs=[selected, practice.conv_type], outputs=change_outputs)

    delete_btn.click(
        lambda: (
            gr.update(visible=True), gr.update(visible=True),
            "Delete this conversation type? Past conversations are kept. "
            "Click “Confirm delete”.",
        ),
        outputs=[confirm_btn, cancel_btn, status],
        queue=False,
    )
    cancel_btn.click(
        lambda: (*hide_confirm, ""), outputs=[confirm_btn, cancel_btn, status], queue=False
    )

    def on_confirm(type_id, current):
        info, error = handlers.delete(type_id)
        return (
            *show(type_id if error else None), _status(info, error), practice_dropdown(current)
        )

    confirm_btn.click(
        on_confirm, inputs=[selected, practice.conv_type], outputs=change_outputs
    )

    return ConversationTypesTab(
        # Only the list is refreshed when the tab is opened, so unsaved typing is kept.
        refresh={
            "fn": lambda type_id: gr.update(choices=handlers.choices(), value=type_id),
            "inputs": [selected],
            "outputs": [type_list],
            "queue": False,
        },
        handlers=handlers,
    )
