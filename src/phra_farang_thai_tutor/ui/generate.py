"""The Generate tab: paste Thai words or phrases, one per line, and make Anki cards.

The transliteration and translation come from the LLM chosen in Settings; the audio from
the TTS model, voice and speed chosen on this tab. The cards are shown in an editable
table, and the export reads that table, so a translation can be fixed before exporting. The cards' parts get the inline
CSS set under "Card styles" (shared with the Vocabulary export).
`GenerateHandlers` holds the logic without Gradio components, for the tests.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import gradio as gr

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.export import export_generated_apkg, export_path
from phra_farang_thai_tutor.generate import (
    TABLE_HEADERS,
    cards_from_rows,
    generate_cards,
    make_audio,
    parse_lines,
)
from phra_farang_thai_tutor.llm import generate_json
from phra_farang_thai_tutor.ui.practice import (
    anki_style_options,
    resolve_model,
    speed_buttons,
    tts_options,
)

if TYPE_CHECKING:
    from phra_farang_thai_tutor.config import Config
    from phra_farang_thai_tutor.tts import TTSManager
    from phra_farang_thai_tutor.ui.practice import PracticeTab

logger = logging.getLogger(__name__)

FIELD_ROMANISATION = "Transliteration"
FIELD_ENGLISH = "Translation"
FIELD_AUDIO = "Audio"
FIELD_CHOICES = [FIELD_ROMANISATION, FIELD_ENGLISH, FIELD_AUDIO]

MAX_WARNINGS_SHOWN = 5


def _summary(warnings: list[str]) -> str:
    shown = "; ".join(warnings[:MAX_WARNINGS_SHOWN])
    more = len(warnings) - MAX_WARNINGS_SHOWN
    return shown + (f" (and {more} more)" if more > 0 else "")


def _status(info: str = "", warnings: list[str] | None = None, error: str = "") -> str:
    lines = [info] if info else []
    if error:
        lines.append(f"⚠ {error}")
    if warnings:
        lines.append(f"⚠ {_summary(warnings)}")
    return "\n\n".join(lines)


class GenerateHandlers:
    """The Generate tab's logic. Methods return messages instead of raising."""

    def __init__(self, config: Config, tts: TTSManager | Any = None, llm: Any = generate_json):
        self.config = config
        self.tts = tts
        self.llm = llm

    def generate(
        self,
        text: str,
        fields: list[str],
        provider: str,
        model: str,
        tts_model: str,
        voice: str | None,
        speed: float,
    ) -> tuple[list[list[str]], str]:
        """`(table rows, status)` for the pasted lines."""
        lines = parse_lines(text)
        if not lines:
            return [], _status(error="Paste some Thai words or phrases first, one per line.")
        fields = list(fields or [])
        want_rom = FIELD_ROMANISATION in fields
        want_en = FIELD_ENGLISH in fields
        if (want_rom or want_en) and not self.config.keys.get(provider):
            label = settings.PROVIDER_LABELS.get(provider, provider)
            return [[thai, "", "", ""] for thai in lines], _status(
                error=f"No {label} API key: the transliteration and translation need the "
                "LLM chosen in Settings."
            )
        result = generate_cards(
            lines,
            want_romanisation=want_rom,
            want_english=want_en,
            want_audio=FIELD_AUDIO in fields,
            provider=provider,
            model=resolve_model(provider, model),
            keys=self.config.keys,
            tts=self.tts,
            tts_model=tts_model,
            voice=voice,
            speed=float(speed or 1.0),
            llm=self.llm,
        )
        info = f"Made {len(result.cards)} cards. Check them below, then export."
        return [c.row() for c in result.cards], _status(info, result.warnings, result.error)

    def play_row(
        self, rows: Any, index: Any, tts_model: str, voice: str | None, speed: float
    ) -> tuple[str | None, str]:
        """`(audio_path, error)` for the Thai of a table row (`index` is `[row, col]`)."""
        if isinstance(index, (list, tuple)):
            index = index[0] if index else None
        try:
            thai = str(_rows(rows)[int(index)][0] or "").strip()
        except (IndexError, TypeError, ValueError):
            return None, ""
        if not thai:
            return None, ""
        path, warning = make_audio(self.tts, thai, tts_model, voice, float(speed or 1.0))
        return (str(path) if path else None), warning

    def export(
        self,
        rows: Any,
        fields: list[str],
        deck_name: str,
        tts_model: str,
        voice: str | None,
        speed: float,
        styles: dict[str, str] | None = None,
    ) -> tuple[str | None, str]:
        """`(path, status)`; path is None when nothing was exported. `styles` is the
        inline CSS by part (the defaults if None)."""
        rows = _rows(rows)
        cards, warnings = cards_from_rows(
            rows,
            want_audio=FIELD_AUDIO in (fields or []),
            tts=self.tts,
            tts_model=tts_model,
            voice=voice,
            speed=float(speed or 1.0),
        )
        if not cards:
            return None, _status(error="Nothing to export: generate some cards first.")
        try:
            path = export_generated_apkg(
                cards, export_path(self.config.exports_dir, "apkg"), deck_name, styles
            )
        except Exception as e:  # report, don't crash the UI
            logger.warning("Export failed: %s", e)
            return None, _status(error=f"Export failed: {e}")
        return str(path), _status(f"Exported {len(cards)} cards to {path}", warnings)


def _rows(value: Any) -> list[list[Any]]:
    """The Dataframe's value as a list of rows (it may be a pandas DataFrame)."""
    if value is None:
        return []
    if hasattr(value, "values") and hasattr(value, "columns"):
        return value.values.tolist()
    return [list(r) for r in value]


def build_generate_tab(
    config: Config, tts: TTSManager | None, practice: PracticeTab, tab: Any = None
) -> GenerateHandlers:
    """Lay out the Generate tab inside the current `gr.Tab` and connect its events.
    `tab`, that `gr.Tab`, shows the saved Anki styles when it is selected."""
    handlers = GenerateHandlers(config, tts)
    prefs = practice.handlers.preferences()

    gr.Markdown(
        "Paste Thai words or phrases, one per line. The transliteration and translation "
        "come from the LLM chosen in Settings."
    )
    lines = gr.Textbox(
        label="Thai words or phrases",
        placeholder="สาธุ\nบิณฑบาต\nขออนุโมทนา",
        lines=8,
        elem_classes=["thai-input"],
    )
    fields = gr.CheckboxGroup(FIELD_CHOICES, value=FIELD_CHOICES, label="Generate")
    with gr.Row(equal_height=True):
        audio_opts = tts_options(
            prefs["tts_model"], prefs["voice"], settings.TTS_SPEED_DEFAULT, "Audio speed"
        )
    generate_btn = gr.Button("Generate", variant="primary")
    status = gr.Markdown("")
    table = gr.Dataframe(
        value=[],
        headers=TABLE_HEADERS,
        type="array",
        interactive=True,
        wrap=True,
        static_columns=[3],
        elem_classes=["vocab-table"],
    )
    player = gr.Audio(label="Click a row to hear it", interactive=False, autoplay=True)
    speed_buttons()
    with gr.Row(equal_height=True):
        deck = gr.Textbox(value=settings.GENERATED_DECK_NAME, label="Anki deck", scale=3)
        export_btn = gr.Button("Export .apkg (Anki)", variant="primary", scale=1)
    export_styles = anki_style_options(practice.handlers.anki_styles)
    if tab is not None:
        tab.select(**export_styles.refresh)
    export_status = gr.Markdown("")
    export_file = gr.File(label="Download", interactive=False)

    def on_generate(text, field_values, provider, model, tts_model, voice, speed):
        if FIELD_AUDIO in (field_values or []) and tts is not None:
            gr.Info("Generating … the TTS model loads on first use, which can take a while.")
        return handlers.generate(text, field_values, provider, model, tts_model, voice, speed)

    generate_btn.click(
        on_generate,
        inputs=[lines, fields, practice.provider, practice.model, *audio_opts.inputs],
        outputs=[table, status],
    )

    def on_select(rows, tts_model, voice, speed, evt: gr.SelectData):
        path, error = handlers.play_row(rows, evt.index, tts_model, voice, speed)
        return (path if path else gr.update()), (_status(error=error) if error else gr.update())

    table.select(
        on_select, inputs=[table, *audio_opts.inputs], outputs=[player, status]
    )

    def on_export(rows, field_values, deck_name, tts_model, voice, speed, *style_values):
        styles = practice.handlers.save_anki_styles(export_styles.styles(style_values))
        path, message = handlers.export(
            rows, field_values, deck_name, tts_model, voice, speed, styles
        )
        return (path if path else None), message

    export_btn.click(
        on_export,
        inputs=[table, fields, deck, *audio_opts.inputs, *export_styles.inputs],
        outputs=[export_file, export_status],
    )
    return handlers
