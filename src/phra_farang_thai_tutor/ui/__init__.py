"""The Gradio UI: puts the tabs together and shows the status bar."""

from __future__ import annotations

import html
import json
import inspect
from typing import TYPE_CHECKING, Any

from phra_farang_thai_tutor import settings
from phra_farang_thai_tutor.resources import load_package_text

if TYPE_CHECKING:
    import gradio as gr

    from phra_farang_thai_tutor.config import Config

TITLE = "Phra Farang Thai Tutor"

FONTS_HEAD = (
    '<link rel="preconnect" href="https://fonts.googleapis.com">'
    '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
    '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?'
    'family=Noto+Sans+Thai:wght@400;600&family=Sarabun:wght@400;600&display=swap">'
)


PLAY_TITLE = "Play this reply"

# The Chatbot's "Like" feedback button is used as a play button (see `ui/practice.py` and
# `styles.css`). Gradio labels it "Like"/"Liked" from its own translations, so rename it
# whenever Gradio renders or relabels it. The `pftt-play` class keeps the ▶ styling.
PLAY_BUTTON_SCRIPT = """
<script>
(() => {
  const TITLE = %s;
  const relabel = () => {
    document.querySelectorAll(
      '.practice-chat button[aria-label="Like"], .practice-chat button[aria-label="Liked"], ' +
      '.practice-chat button[title="Like"], .practice-chat button[title="Liked"]'
    ).forEach((b) => {
      b.classList.add("pftt-play");
      if (b.getAttribute("aria-label") !== TITLE) b.setAttribute("aria-label", TITLE);
      if (b.getAttribute("title") !== TITLE) b.setAttribute("title", TITLE);
    });
  };
  const start = () => {
    relabel();
    new MutationObserver(relabel).observe(document.body, {
      childList: true, subtree: true, attributes: true,
      attributeFilter: ["aria-label", "title"],
    });
  };
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
})();
</script>
""" % json.dumps(PLAY_TITLE)


def appearance() -> dict[str, str]:
    """The page CSS and `<head>` additions."""
    return {
        "css": load_package_text("ui/styles.css"),
        "head": FONTS_HEAD + PLAY_BUTTON_SCRIPT,
    }


def _split_appearance(gr_module: Any) -> tuple[dict[str, str], dict[str, str]]:
    """Gradio 5 takes `css`/`head` in `Blocks()`, Gradio 6 in `launch()`.

    Returns `(blocks_kwargs, launch_kwargs)`.
    """
    look = appearance()
    blocks_params = inspect.signature(gr_module.Blocks.__init__).parameters
    if "css" in blocks_params:
        return look, {}
    return {}, look


def status_html(config: Config) -> str:
    """The status bar: provider keys, storage location, Drive status and warnings."""
    parts = []
    for provider, label in settings.PROVIDER_LABELS.items():
        ok = bool(config.keys.get(provider))
        mark = "✓" if ok else "✗ no API key"
        parts.append(f"<span class='status-item'>{html.escape(label)}: {mark}</span>")
    if config.in_colab:
        drive = "Drive ✓" if config.drive_ok else "Drive ✗ (data won't persist)"
        parts.append(f"<span class='status-item'>{drive}</span>")
    parts.append(f"<span class='status-item'>DB: <code>{html.escape(str(config.db_path))}</code></span>")
    out = "<div class='status-bar'>" + " · ".join(parts) + "</div>"
    for w in config.warnings:
        out += f"<div class='status-warning'>⚠ {html.escape(w)}</div>"
    return out


def build_ui(config: Config, storage: Any = None, tts: Any = None) -> gr.Blocks:
    """Build the whole app. Call `launch_kwargs(demo)` for the extra `launch()` arguments."""
    import gradio as gr

    blocks_kwargs, launch_extra = _split_appearance(gr)
    with gr.Blocks(title=TITLE, **blocks_kwargs) as demo:
        gr.Markdown(f"# {TITLE}")
        with gr.Row(equal_height=True, elem_classes=["top-bar"]):
            if storage is not None:
                from phra_farang_thai_tutor.ui.practice import TOGGLE_SETTINGS_JS

                gr.Button(
                    "☰ Settings", size="sm", scale=0, min_width=110,
                    elem_classes=["settings-toggle"],
                ).click(None, js=TOGGLE_SETTINGS_JS, queue=False)
            gr.HTML(status_html(config), elem_id="status-bar")
        with gr.Tabs() as tabs:
            with gr.Tab("Practice", id="practice"):
                if storage is None:
                    gr.Markdown("Conversation practice needs the database.")
                else:
                    from phra_farang_thai_tutor.ui.practice import build_practice_tab

                    practice = build_practice_tab(config, storage, tts=tts)
                    demo.practice = practice  # type: ignore[attr-defined]
                    demo.load(**practice.page_load)
            with gr.Tab("Vocabulary", id="vocabulary") as vocab_tab:
                practice = getattr(demo, "practice", None)
                if storage is None or practice is None:
                    gr.Markdown("The vocabulary bank needs the database.")
                else:
                    from phra_farang_thai_tutor.ui.vocabulary import (
                        build_vocabulary_tab,
                    )

                    vocabulary = build_vocabulary_tab(config, storage, tts, practice)
                    demo.vocabulary = vocabulary  # type: ignore[attr-defined]
                    # Keywords saved on the Practice tab show up when the tab is opened.
                    vocab_tab.select(**vocabulary.refresh)
            with gr.Tab("History", id="history") as history_tab:
                practice = getattr(demo, "practice", None)
                if practice is None:
                    gr.Markdown("The conversation history needs the database.")
                else:
                    from phra_farang_thai_tutor.ui.history import build_history_tab

                    history = build_history_tab(storage, practice, tabs)
                    demo.history_tab = history  # type: ignore[attr-defined]
                    # Conversations held since the page loaded show up when it is opened.
                    history_tab.select(**history.refresh)
            with gr.Tab("Conversation types", id="conversation_types") as types_tab:
                practice = getattr(demo, "practice", None)
                if practice is None:
                    gr.Markdown("Custom conversation types need the database.")
                else:
                    from phra_farang_thai_tutor.ui.conversation_types import (
                        build_conversation_types_tab,
                    )

                    types = build_conversation_types_tab(storage, practice)
                    demo.conversation_types = types  # type: ignore[attr-defined]
                    types_tab.select(**types.refresh)
    demo._phra_launch_kwargs = launch_extra  # type: ignore[attr-defined]
    return demo


def launch_kwargs(demo: Any) -> dict[str, str]:
    """Arguments `build_ui` could not pass to `Blocks()` and must go to `launch()`."""
    return dict(getattr(demo, "_phra_launch_kwargs", {}))
