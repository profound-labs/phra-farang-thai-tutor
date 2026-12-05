"""The Generate tab: paste Thai words or phrases, one per line, or upload or paste a TSV
file, and make Anki cards.

The transliteration and translation come from the LLM chosen in Settings; the audio from
the TTS model, voice and speed chosen on this tab. The cards are shown in an editable
table, and the export reads that table, so a translation can be fixed before exporting.
An uploaded or pasted TSV fills the table as it is; Generate then fills in the empty
cells of the fields ticked (or replaces them all, if asked). The cards' parts get the
inline CSS set under "Card styles" (shared with the Vocabulary export).
`GenerateHandlers` holds the logic without Gradio components, for the tests.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

import gradio as gr

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.export import (
    export_generated_apkg,
    export_generated_tsv,
    export_path,
)
from phra_farang_thai_tutor.generate import (
    SPLIT_SPACES_DEFAULT,
    SPLIT_SPACES_MIN,
    TABLE_HEADERS,
    GeneratedCard,
    cards_from_rows,
    cards_from_table,
    generate_cards,
    make_audio,
    parse_lines,
    parse_tsv,
)
from phra_farang_thai_tutor.llm import generate_json
from phra_farang_thai_tutor.ui.practice import (
    anki_style_options,
    resolve_model,
    restart_player,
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
MAX_UPLOAD_BYTES = 5 * 1024 * 1024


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

    def load_tsv(self, path: str | None) -> tuple[list[list[str]] | None, str]:
        """`(table rows, status)` for an uploaded TSV file; rows is None when the file
        could not be read, so the table is left as it was."""
        if not path:
            return None, ""
        name = Path(path).name
        try:
            data = Path(path).read_bytes()
        except OSError as e:
            return None, _status(error=f"Couldn't read {name}: {e}")
        if len(data) > MAX_UPLOAD_BYTES:
            return None, _status(error=f"{name} is too large (over 5 MB).")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return None, _status(error=f"{name} is not UTF-8 text. Save it as UTF-8 "
                                 "tab-separated text and upload it again.")
        return _load_tsv_text(text, name, name)

    def load_tsv_text(self, text: str | None) -> tuple[list[list[str]] | None, str]:
        """`(table rows, status)` for TSV content pasted into the tab, as `load_tsv`."""
        text = text or ""
        if not text.strip():
            return None, _status(error="Paste some TSV content first (tab-separated: "
                                 "Thai, Transliteration, Translation).")
        if len(text.encode("utf-8")) > MAX_UPLOAD_BYTES:
            return None, _status(error="The pasted TSV is too large (over 5 MB).")
        return _load_tsv_text(text.lstrip("\ufeff"), "the pasted TSV", "Pasted TSV")

    def generate(
        self,
        text: str,
        fields: list[str],
        provider: str,
        model: str,
        tts_model: str,
        voice: str | None,
        speed: float,
        rows: Any = None,
        replace: bool = False,
        split_spaces: int | None = None,
    ) -> tuple[list[list[str]], str]:
        """`(table rows, status)` for the pasted lines or, when none are pasted, the
        table's rows (an uploaded file, or cards made before): their empty cells of the
        fields ticked are filled in, or all of them if `replace`. A run of
        `split_spaces` spaces ends a pasted line too (None: only line breaks do)."""
        lines = parse_lines(text, split_spaces)
        cards = [GeneratedCard(thai) for thai in lines] or cards_from_table(_rows(rows))
        if not cards:
            return [], _status(error="Paste some Thai words or phrases first, one per "
                               "line, or upload or paste a TSV file.")
        fields = list(fields or [])
        want_rom = FIELD_ROMANISATION in fields
        want_en = FIELD_ENGLISH in fields
        needs_llm = any(
            (want_rom and (replace or not c.romanisation))
            or (want_en and (replace or not c.english))
            for c in cards
        )
        if needs_llm and not self.config.keys.get(provider):
            label = settings.PROVIDER_LABELS.get(provider, provider)
            return [c.row() for c in cards], _status(
                error=f"No {label} API key: the transliteration and translation need the "
                "LLM chosen in Settings."
            )
        result = generate_cards(
            cards,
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
            replace=bool(replace),
        )
        info = f"Made {len(result.cards)} cards"
        filled = [f"{n} {label}{'' if n == 1 else 's'}" for n, label in (
            (result.filled.get("romanisation", 0), "transliteration"),
            (result.filled.get("english", 0), "translation"),
        ) if n]
        if not lines and (want_rom or want_en):  # filled in a table
            info += f", with {' and '.join(filled) or 'nothing'} filled in"
        info += ". Check them below, then export."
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

    def export_tsv(self, rows: Any) -> tuple[str | None, str]:
        """`(path, status)` of the table as a TSV file (no audio), which can be
        uploaded again later."""
        cards = [
            {"thai": c.thai, "romanisation": c.romanisation, "english": c.english}
            for c in cards_from_table(_rows(rows))
        ]
        if not cards:
            return None, _status(error="Nothing to export: generate some cards first.")
        try:
            path = export_generated_tsv(cards, export_path(self.config.exports_dir, "tsv"))
        except Exception as e:  # report, don't crash the UI
            logger.warning("TSV export failed: %s", e)
            return None, _status(error=f"Export failed: {e}")
        return str(path), _status(f"Exported {len(cards)} rows to {path}")


def _load_tsv_text(
    text: str, name: str, error_prefix: str
) -> tuple[list[list[str]] | None, str]:
    """`(table rows, status)` for TSV text; `name` says where it came from."""
    imported = parse_tsv(text)
    if imported.error:
        return None, _status(error=f"{error_prefix}: {imported.error}")
    info = (f"Loaded {len(imported.rows)} rows from {name} (columns: "
            f"{', '.join(imported.columns)}). Tick what to generate, then click "
            "Generate to fill in the empty cells.")
    warnings = ([f"Ignored the columns: {', '.join(imported.ignored)}"]
                if imported.ignored else None)
    return imported.rows, _status(info, warnings)


def _split_spaces(on: Any, spaces: Any) -> int | None:
    """How many spaces end a pasted line, from the tab's two controls (None: off)."""
    if not on:
        return None
    try:
        return max(SPLIT_SPACES_MIN, int(spaces))
    except (TypeError, ValueError):
        return SPLIT_SPACES_DEFAULT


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
        "Paste Thai words or phrases, one per line, or upload or paste a TSV file with a "
        "Thai column (and Transliteration and Translation columns, if you have them). The "
        "transliteration and translation come from the LLM chosen in Settings."
    )
    lines = gr.Textbox(
        label="Thai words or phrases",
        placeholder="สาธุ\nบิณฑบาต\nขออนุโมทนา",
        lines=8,
        elem_classes=["thai-input"],
    )
    with gr.Row(equal_height=True):
        split = gr.Checkbox(
            value=False,
            label="Split lines on runs of spaces",
            info="For text copied from a terminal, which can join lines padded with "
            "spaces.",
            scale=3,
        )
        split_spaces = gr.Number(
            value=SPLIT_SPACES_DEFAULT,
            minimum=SPLIT_SPACES_MIN,
            precision=0,
            step=1,
            label="Spaces that end a line",
            interactive=False,
            scale=1,
        )
    split.change(lambda on: gr.update(interactive=bool(on)), inputs=[split],
                 outputs=[split_spaces])
    upload = gr.File(
        label="…or upload a TSV file (tab-separated: Thai, Transliteration, Translation)",
        file_types=[".tsv", ".txt"],
        type="filepath",
        height=90,
    )
    with gr.Accordion("…or paste TSV content", open=False):
        tsv_text = gr.Textbox(
            label="TSV content (tab-separated: Thai, Transliteration, Translation)",
            placeholder="Thai\tTransliteration\tTranslation\nสาธุ\tsā-thú\twell said",
            lines=6,
            max_lines=20,
            elem_classes=["thai-input"],
        )
        load_tsv_btn = gr.Button("Load into the table")
    fields = gr.CheckboxGroup(FIELD_CHOICES, value=FIELD_CHOICES, label="Generate")
    replace = gr.Checkbox(
        value=False,
        label="Replace the transliterations and translations already in the table",
        info="Unticked, Generate only fills in the empty cells.",
    )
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
        export_tsv_btn = gr.Button("Export .tsv", scale=1)
    export_styles = anki_style_options(practice.handlers.anki_styles)
    if tab is not None:
        tab.select(**export_styles.refresh)
    export_status = gr.Markdown("")
    export_file = gr.File(label="Download", interactive=False)

    def on_upload(path):
        rows, message = handlers.load_tsv(path)
        if rows is None:
            return gr.update(), message, gr.update()
        # Clear the pasted lines, so that Generate works on the loaded rows.
        return rows, message, ""

    upload.upload(on_upload, inputs=[upload], outputs=[table, status, lines])

    def on_paste_tsv(text):
        rows, message = handlers.load_tsv_text(text)
        if rows is None:
            return gr.update(), message, gr.update()
        return rows, message, ""

    load_tsv_btn.click(on_paste_tsv, inputs=[tsv_text], outputs=[table, status, lines])

    def on_generate(text, split_on, spaces, rows, field_values, replace_values, provider,
                    model, tts_model, voice, speed):
        if FIELD_AUDIO in (field_values or []) and tts is not None:
            gr.Info("Generating … the TTS model loads on first use, which can take a while.")
        return handlers.generate(text, field_values, provider, model, tts_model, voice,
                                 speed, rows=rows, replace=replace_values,
                                 split_spaces=_split_spaces(split_on, spaces))

    generate_btn.click(
        on_generate,
        inputs=[lines, split, split_spaces, table, fields, replace, practice.provider,
                practice.model,
                *audio_opts.inputs],
        outputs=[table, status],
    )

    def on_select(rows, tts_model, voice, speed, evt: gr.SelectData):
        path, error = handlers.play_row(rows, evt.index, tts_model, voice, speed)
        return (path if path else gr.update()), (_status(error=error) if error else gr.update())

    table.select(
        restart_player(on_select), inputs=[table, *audio_opts.inputs], outputs=[player, status]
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
    export_tsv_btn.click(
        handlers.export_tsv, inputs=[table], outputs=[export_file, export_status]
    )
    return handlers
