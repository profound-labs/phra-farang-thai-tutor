"""The Vocabulary tab: filters, the table of entries, the edit form and the export.

`VocabularyHandlers` holds the logic without Gradio components, so it can be tested with a
temporary `Storage` and a fake TTS. `build_vocabulary_tab` lays out the tab. Saving and
playing use the TTS model and voice chosen in Settings; the export panel, hidden until the
"Export" button is clicked, has its own TTS model, voice and speed, and the inline CSS
of the Anki cards' parts (shared with the Generate tab and kept as a preference).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import gradio as gr

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.export import export_apkg, export_csv, export_path
from phra_farang_thai_tutor.ui.practice import (
    anki_style_options,
    restart_player,
    speed_buttons,
    tts_options,
)
from phra_farang_thai_tutor.vocab import (
    FORM_FIELDS,
    TABLE_HEADERS,
    VocabService,
    audio_file,
    table_rows,
)

if TYPE_CHECKING:
    from phra_farang_thai_tutor.config import Config
    from phra_farang_thai_tutor.storage import Storage
    from phra_farang_thai_tutor.tts import TTSManager
    from phra_farang_thai_tutor.ui.practice import PracticeTab

logger = logging.getLogger(__name__)

ALL_TAGS = ""
ALL_TAGS_LABEL = "All tags"
NEW_ENTRY_HEADING = "**New entry**"

SCOPE_ALL = "All entries"
SCOPE_FILTER = "Current filter"
EXPORT_APKG = "apkg"
EXPORT_CSV = "csv"
EXPORT_SHOW = "⤓ Export"
EXPORT_HIDE = "✕ Close export"


def empty_form() -> dict[str, Any]:
    return {f: (False if f == "is_monastic_term" else "") for f in FORM_FIELDS}


@dataclass
class TableData:
    rows: list[list[Any]]
    ids: list[int]


class VocabularyHandlers:
    """The Vocabulary tab's logic. Methods return messages instead of raising."""

    def __init__(self, config: Config, storage: Storage, tts: TTSManager | Any = None):
        self.storage = storage
        self.exports_dir = config.exports_dir
        self.service = VocabService(storage, tts, config.data_dir)

    def table(self, search: str = "", tag: str = ALL_TAGS, monastic_only: bool = False) -> TableData:
        entries = self.storage.list_vocab(
            search=search or None, tag=tag or None, monastic_only=bool(monastic_only)
        )
        return TableData(table_rows(entries), [e["id"] for e in entries])

    def export(
        self,
        kind: str,
        scope: str,
        search: str = "",
        tag: str = ALL_TAGS,
        monastic_only: bool = False,
        model: str = "",
        voice: str | None = None,
        speed: float = 1.0,
        styles: dict[str, str] | None = None,
    ) -> tuple[str | None, str, str]:
        """Export to `exports/` as `.apkg` (with audio) or `.csv`.

        `scope` is `SCOPE_ALL` or `SCOPE_FILTER` (the table's current filters). The audio
        is spoken with the given TTS model, voice and speed (cached, so a repeat export is
        quick); an entry's stored audio is the fallback if that fails. An entry without
        stored audio gets it at speed 1.0, as saving it would have. `styles` is the
        inline CSS by part for the `.apkg` (the defaults if None). Returns
        `(path, info, warning)`; path is None when nothing was exported.
        """
        if scope == SCOPE_FILTER:
            entries = self.storage.list_vocab(
                search=search or None, tag=tag or None, monastic_only=bool(monastic_only)
            )
        else:
            entries = self.storage.list_vocab()
        if not entries:
            return None, "", "Nothing to export: no entries match."
        out = export_path(self.exports_dir, kind)
        try:
            if kind == EXPORT_APKG:

                tts = self.service.tts

                def resolver(entry: dict[str, Any]) -> Any:
                    if speed == 1.0 and audio_file(entry, self.service.data_dir) is None:
                        return self.service.audio_for(entry["id"], model, voice)
                    return tts.synthesize(entry["thai"], model, voice, speed)

                path, warnings = export_apkg(
                    entries, self.service.data_dir, out,
                    audio_resolver=resolver if tts else None,
                    regenerate_audio=True,
                    styles=styles,
                )
            else:
                path, warnings = export_csv(entries, out), []
        except Exception as e:  # report, don't crash the UI
            logger.warning("Export failed: %s", e)
            return None, "", f"Export failed: {e}"
        info = f"Exported {len(entries)} entries to {path}"
        warning = ""
        if warnings:
            shown = "; ".join(warnings[:5])
            more = f" (and {len(warnings) - 5} more)" if len(warnings) > 5 else ""
            warning = f"{len(warnings)} entries exported without audio: {shown}{more}"
        return str(path), info, warning

    def tag_choices(self) -> list[tuple[str, str]]:
        return [(ALL_TAGS_LABEL, ALL_TAGS)] + [(t, t) for t in self.storage.list_tags()]

    def entry_id_at(self, ids: list[int], index: Any) -> int | None:
        """The entry id of a table row. `index` is the Dataframe's `[row, col]`."""
        if isinstance(index, (list, tuple)):
            index = index[0] if index else None
        try:
            return ids[int(index)]
        except (IndexError, TypeError, ValueError):
            return None

    def form_for(self, vocab_id: int | None) -> dict[str, Any]:
        """The form values for an entry; an empty form if it is gone or None."""
        entry = self.storage.get_vocab(vocab_id) if vocab_id is not None else None
        if entry is None:
            return empty_form()
        return {f: entry.get(f, "") for f in FORM_FIELDS}

    def save(
        self, vocab_id: int | None, fields: dict[str, Any], model: str, voice: str | None
    ) -> tuple[int | None, str, str]:
        """Returns `(id, info, error)`. On failure the id is unchanged."""
        try:
            new_id, warning = self.service.save_entry(vocab_id, fields, model, voice)
        except ValueError as e:
            return vocab_id, "", str(e)
        except Exception as e:
            logger.warning("Saving vocabulary entry failed: %s", e)
            return vocab_id, "", f"Saving failed: {e}"
        verb = "Added" if vocab_id is None else "Saved"
        return new_id, f"{verb} “{fields.get('thai', '').strip()}” ✓", warning

    def delete(self, vocab_id: int | None) -> tuple[str, str]:
        """Returns `(info, error)`."""
        if vocab_id is None:
            return "", "Select an entry first."
        entry = self.storage.get_vocab(vocab_id)
        self.storage.delete_vocab(vocab_id)
        return f"Deleted “{(entry or {}).get('thai', '')}”.", ""

    def play(
        self, vocab_id: int | None, fields: dict[str, Any], model: str, voice: str | None
    ) -> tuple[str | None, str]:
        """`(audio_path, error)`. A saved entry uses (or makes) its stored audio; an unsaved
        form speaks its Thai text without storing anything."""
        try:
            if vocab_id is not None and self.storage.get_vocab(vocab_id) is not None:
                return str(self.service.audio_for(vocab_id, model, voice)), ""
            thai = (fields.get("thai") or "").strip()
            if not thai:
                return None, "Nothing to play: the Thai field is empty."
            if self.service.tts is None:
                return None, "Text-to-speech is not available."
            return str(self.service.tts.synthesize(thai, model, voice, 1.0)), ""
        except Exception as e:
            logger.warning("Vocabulary audio failed: %s", e)
            return None, f"Text-to-speech failed: {e}"


@dataclass
class VocabularyTab:
    refresh: Any  # call as an event handler: `tab.select(**vocab_tab.refresh)`
    handlers: VocabularyHandlers
    styles_refresh: Any = None  # likewise, for the export's Anki styles


def _status(info: str = "", error: str = "") -> str:
    lines = []
    if info:
        lines.append(info)
    if error:
        lines.append(f"⚠ {error}")
    return "\n\n".join(lines)


def build_vocabulary_tab(
    config: Config, storage: Storage, tts: TTSManager | None, practice: PracticeTab
) -> VocabularyTab:
    """Lay out the Vocabulary tab inside the current `gr.Tab` and connect its events."""
    handlers = VocabularyHandlers(config, storage, tts)
    data0 = handlers.table()

    ids = gr.State(data0.ids)
    selected = gr.State(None)  # the id in the form; None for a new entry
    export_shown = gr.State(False)

    with gr.Row(equal_height=True):
        search = gr.Textbox(
            label="Search", placeholder="Thai, romanisation or English", scale=3
        )
        tag = gr.Dropdown(handlers.tag_choices(), value=ALL_TAGS, label="Tag", scale=2)
        monastic = gr.Checkbox(
            label="Monastic terms only", scale=1, elem_classes=["monastic-filter"]
        )
        export_toggle = gr.Button(
            EXPORT_SHOW, size="sm", scale=0, min_width=110, elem_classes=["export-toggle"]
        )

    prefs = practice.handlers.preferences()
    with gr.Group(visible=False, elem_classes=["vocab-export"]) as export_panel:
        with gr.Row(equal_height=True):
            scope = gr.Radio([SCOPE_ALL, SCOPE_FILTER], value=SCOPE_ALL, label="Export")
            export_tts = tts_options(
                prefs["tts_model"], prefs["voice"], settings.TTS_SPEED_DEFAULT,
                "Audio speed",
            )
        export_styles = anki_style_options(practice.handlers.anki_styles)
        with gr.Row():
            apkg_btn = gr.Button("Export .apkg (Anki, with audio)", variant="primary")
            csv_btn = gr.Button("Export CSV")
        export_status = gr.Markdown("")
        export_file = gr.File(label="Download", interactive=False)

    table = gr.Dataframe(
        value=data0.rows,
        headers=TABLE_HEADERS,
        interactive=False,
        wrap=True,
        elem_classes=["vocab-table"],
    )

    with gr.Group(elem_classes=["vocab-form"]):
        heading = gr.Markdown(NEW_ENTRY_HEADING)
        with gr.Row():
            thai = gr.Textbox(label="Thai", elem_classes=["thai-input"])
            romanisation = gr.Textbox(label="Romanisation")
            english = gr.Textbox(label="English")
        with gr.Row():
            part_of_speech = gr.Textbox(label="Part of speech")
            conversation_type = gr.Textbox(label="Conversation type")
            tags = gr.Textbox(label="Tags", placeholder="comma-separated")
            is_monastic = gr.Checkbox(label="Monastic term")
        with gr.Row():
            example_thai = gr.Textbox(label="Example (Thai)", elem_classes=["thai-input"])
            example_english = gr.Textbox(label="Example (English)")
    form = {
        "thai": thai,
        "romanisation": romanisation,
        "english": english,
        "part_of_speech": part_of_speech,
        "is_monastic_term": is_monastic,
        "example_thai": example_thai,
        "example_english": example_english,
        "conversation_type": conversation_type,
        "tags": tags,
    }
    form_inputs = [form[f] for f in FORM_FIELDS]

    with gr.Row():
        save_btn = gr.Button("Save", variant="primary", min_width=80)
        new_btn = gr.Button("Add new", min_width=80)
        play_btn = gr.Button("🔊 Play", min_width=80)
        delete_btn = gr.Button("Delete", variant="stop", min_width=80)
        confirm_btn = gr.Button("Confirm delete", variant="stop", visible=False, min_width=80)
        cancel_btn = gr.Button("Cancel", visible=False, min_width=80)
    status = gr.Markdown("")
    player = gr.Audio(label="Vocabulary audio", interactive=False, autoplay=True)
    speed_buttons()

    tts_inputs = [practice.tts_model, practice.voice]
    filters = [search, tag, monastic]

    def form_values(values: dict[str, Any]) -> list[Any]:
        return [values[f] for f in FORM_FIELDS]

    def fields_from(args: tuple[Any, ...]) -> dict[str, Any]:
        return dict(zip(FORM_FIELDS, args, strict=True))

    def heading_for(vocab_id: int | None, values: dict[str, Any]) -> str:
        if vocab_id is None:
            return NEW_ENTRY_HEADING
        return f"**Editing:** {values.get('thai', '')}"

    def table_updates(search_value, tag_value, monastic_value):
        data = handlers.table(search_value, tag_value, monastic_value)
        choices = handlers.tag_choices()
        values = [v for _, v in choices]
        tag_update = gr.update(
            choices=choices, value=tag_value if tag_value in values else ALL_TAGS
        )
        return data.rows, data.ids, tag_update

    hide_confirm = (gr.update(visible=False), gr.update(visible=False))
    table_outputs = [table, ids, tag]

    refresh = table_updates

    for event in (search.change, tag.input, monastic.input):
        event(refresh, inputs=filters, outputs=table_outputs, queue=False)

    def on_select(id_list, evt: gr.SelectData):
        vocab_id = handlers.entry_id_at(id_list, evt.index)
        values = handlers.form_for(vocab_id)
        return (vocab_id, heading_for(vocab_id, values), *form_values(values),
                *hide_confirm, "")

    select_outputs = [selected, heading, *form_inputs, confirm_btn, cancel_btn, status]
    table.select(on_select, inputs=[ids], outputs=select_outputs, queue=False)

    def on_new():
        return None, NEW_ENTRY_HEADING, *form_values(empty_form()), *hide_confirm, ""

    new_btn.click(on_new, outputs=select_outputs, queue=False)

    def on_save(vocab_id, model, voice_value, search_value, tag_value, monastic_value, *values):
        fields = fields_from(values)
        if not handlers.service.tts or not handlers.service.tts.is_loaded(model):
            gr.Info("Loading TTS model … (first use downloads it)")
        new_id, info, error = handlers.save(vocab_id, fields, model, voice_value)
        # On success, show the entry as stored (e.g. tidied tags); on failure, keep the form.
        saved = handlers.form_for(new_id) if info else fields
        return (
            new_id, heading_for(new_id, saved), *form_values(saved),
            *table_updates(search_value, tag_value, monastic_value),
            _status(info, error),
        )

    save_btn.click(
        on_save,
        inputs=[selected, *tts_inputs, *filters, *form_inputs],
        outputs=[selected, heading, *form_inputs, *table_outputs, status],
    )

    def on_delete(vocab_id):
        if vocab_id is None:
            return gr.update(), gr.update(), _status(error="Select an entry first.")
        return gr.update(visible=True), gr.update(visible=True), \
            "Delete this entry? Click “Confirm delete”."

    delete_btn.click(
        on_delete, inputs=[selected], outputs=[confirm_btn, cancel_btn, status], queue=False
    )
    cancel_btn.click(lambda: (*hide_confirm, ""), outputs=[confirm_btn, cancel_btn, status],
                     queue=False)

    def on_confirm(vocab_id, search_value, tag_value, monastic_value):
        info, error = handlers.delete(vocab_id)
        return (
            None, NEW_ENTRY_HEADING, *form_values(empty_form()), *hide_confirm,
            _status(info, error), *table_updates(search_value, tag_value, monastic_value),
        )

    confirm_btn.click(
        on_confirm,
        inputs=[selected, *filters],
        outputs=[*select_outputs, *table_outputs],
    )

    def on_play(vocab_id, model, voice_value, *values):
        if not handlers.service.tts or not handlers.service.tts.is_loaded(model):
            gr.Info("Loading TTS model … (first use downloads it)")
        path, error = handlers.play(vocab_id, fields_from(values), model, voice_value)
        return (path if path else gr.update()), (_status(error=error) if error else gr.update())

    play_btn.click(
        restart_player(on_play), inputs=[selected, *tts_inputs, *form_inputs], outputs=[player, status]
    )

    def on_toggle_export(shown):
        shown = not shown
        return shown, gr.update(visible=shown), EXPORT_HIDE if shown else EXPORT_SHOW

    export_toggle.click(
        on_toggle_export, inputs=[export_shown],
        outputs=[export_shown, export_panel, export_toggle], queue=False,
    )

    def on_export(kind, scope_value, search_value, tag_value, monastic_value, model,
                  voice_value, speed_value, *style_values):
        styles = None
        if kind == EXPORT_APKG:
            gr.Info("Exporting … audio is generated first, which can take a while.")
            styles = practice.handlers.save_anki_styles(export_styles.styles(style_values))
        path, info, warning = handlers.export(
            kind, scope_value, search_value, tag_value, monastic_value, model, voice_value,
            float(speed_value or 1.0), styles,
        )
        return (path if path else None), _status(info, warning)

    export_inputs = [scope, *filters, *export_tts.inputs, *export_styles.inputs]
    apkg_btn.click(
        lambda *a: on_export(EXPORT_APKG, *a), inputs=export_inputs,
        outputs=[export_file, export_status],
    )
    csv_btn.click(
        lambda *a: on_export(EXPORT_CSV, *a), inputs=export_inputs,
        outputs=[export_file, export_status],
    )

    return VocabularyTab(
        refresh={"fn": refresh, "inputs": filters, "outputs": table_outputs, "queue": False},
        handlers=handlers,
        styles_refresh=export_styles.refresh,
    )
