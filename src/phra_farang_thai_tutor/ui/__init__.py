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


PLAYBACK_RATES = (0.25, 0.5, 1.0)
PLAYBACK_RATE_KEY = "pftt-playback-rate"

# The playback speed of every audio player, chosen with the `.pftt-speed` buttons (see
# `speed_buttons_html`) and kept in localStorage, so it holds for every new phrase and
# across visits. Gradio's players play through WaveSurfer, whose <audio> element is not in
# the page, so the speed is set in `HTMLMediaElement.play`, which every player goes through
# (autoplay too); a capturing "play" listener covers <audio> elements that are in the page.
SPEED_SCRIPT = """
<script>
(() => {
  const KEY = %s, RATES = %s;
  let rate = parseFloat(localStorage.getItem(KEY));
  if (!RATES.includes(rate)) rate = 1;
  const playing = new Set();  // WeakRefs to the media elements that have played
  const apply = (m) => {
    if (m.playbackRate !== rate) m.playbackRate = rate;
    m.defaultPlaybackRate = rate;
    m.preservesPitch = true;
    playing.add(new WeakRef(m));
  };
  const play = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function (...args) {
    apply(this);
    return play.apply(this, args);
  };
  document.addEventListener("play", (e) => {
    if (e.target instanceof HTMLMediaElement) apply(e.target);
  }, true);
  const mark = () => document.querySelectorAll(".pftt-speed button[data-rate]").forEach(
    (b) => b.classList.toggle("selected", parseFloat(b.dataset.rate) === rate));
  document.addEventListener("click", (e) => {
    const b = e.target.closest && e.target.closest(".pftt-speed button[data-rate]");
    if (!b) return;
    rate = parseFloat(b.dataset.rate);
    localStorage.setItem(KEY, String(rate));
    for (const ref of [...playing]) {
      const m = ref.deref();
      if (m) apply(m); else playing.delete(ref);
    }
    mark();
  });
  const start = () => {
    mark();
    new MutationObserver(mark).observe(document.body, { childList: true, subtree: true });
  };
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
})();
</script>
""" % (json.dumps(PLAYBACK_RATE_KEY), json.dumps(list(PLAYBACK_RATES)))


MIC_ELEM_ID = "pftt-mic"

# Asks for the microphone before Gradio's recorder does, and says why it failed.
#
# Gradio's recorder throws away the browser's refusal, so a blocked microphone made the
# Record button do nothing, without a word. A phone browser (Firefox on Android) can
# also refuse without asking, e.g. when the phone denies the browser app the microphone.
# So the first tap on Record asks for the microphone here, straight from the tap: on
# success the tap is passed on to Gradio, on failure the reason is shown under the
# recorder. Failures in Gradio's own request (logged as "Error accessing the
# microphone") are shown too.
MIC_PERMISSION_SCRIPT = """
<script>
(() => {
  const MIC_ID = %s;
  let granted = false, passing = false;
  const advice = (name) => {
    switch (name) {
      case "NotAllowedError": case "SecurityError":
        return "The microphone is blocked for this page. Allow it in the site's " +
          "permissions (the icon left of the address), check in the phone's settings " +
          "that the browser app may use the microphone, then reload the page.";
      case "NotFoundError": case "OverconstrainedError":
        return "The browser found no microphone. Check in the phone's settings that " +
          "the browser app may use the microphone, then reload the page.";
      case "NotReadableError": case "AbortError":
        return "The microphone could not be started. Close other apps that may be " +
          "using it (a call, a voice recorder) and try again.";
      default:
        return "The microphone could not be started.";
    }
  };
  const show = (text) => {
    const root = document.getElementById(MIC_ID);
    if (!root) return;
    let note = root.querySelector(".pftt-mic-error");
    if (!text) { note?.remove(); return; }
    if (!note) {
      note = document.createElement("div");
      note.className = "pftt-mic-error";
      note.setAttribute("role", "alert");
      root.appendChild(note);
    }
    note.textContent = text;
  };
  const showError = (err) => {
    const name = err && err.name ? err.name : "";
    const msg = err && err.message ? err.message : String(err || "");
    show(advice(name) + (name || msg ? ` (${[name, msg].filter(Boolean).join(": ")})` : ""));
  };
  document.addEventListener("click", async (ev) => {
    const btn = ev.target.closest && ev.target.closest(`#${MIC_ID} .record-button`);
    if (!btn || granted || passing) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    if (!window.isSecureContext || !navigator.mediaDevices ||
        !navigator.mediaDevices.getUserMedia) {
      show("This browser gives the page no microphone. Open the https link in Chrome, " +
        "Firefox or Safari itself, not in a chat app's built-in browser.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      stream.getTracks().forEach((t) => t.stop());
    } catch (err) {
      showError(err);
      return;
    }
    granted = true;
    show("");
    if (btn.isConnected) {
      passing = true;
      try { btn.click(); } finally { passing = false; }
    }
  }, true);
  window.addEventListener("unhandledrejection", (ev) => {
    const r = ev.reason;
    const msg = r && r.message ? r.message : String(r || "");
    if (!/microphone/i.test(msg)) return;
    const m = /: (\\w+Error)\\b/.exec(msg);
    showError({ name: m ? m[1] : "", message: msg });
  });
})();
</script>
""" % json.dumps(MIC_ELEM_ID)


SEND_REC_ELEM_ID = "pftt-send-rec"

# Classes of a suggested reply's recording buttons (see `turn_panel` in ui/practice.py).
SAY_RECORD_CLASS = "pftt-say-record"
SAY_RERECORD_CLASS = "pftt-say-rerecord"
SAY_SEND_CLASS = "pftt-say-send"
# Set on the suggestion row whose phrase is being recorded; styles.css then shows its
# Re-record and Send buttons instead of Record.
SAY_ACTIVE_ATTR = "data-pftt-rec"

# A suggested reply's 🎤 button: read the phrase aloud and send it as a recording.
#
# The buttons drive the conversation's recorder (`MIC_ELEM_ID`) through its own buttons,
# so recording, the microphone check (MIC_PERMISSION_SCRIPT) and sending
# (`SEND_REC_ELEM_ID`, which stops a running recording first) work as they do there.
# - Record: starts the recorder and marks the row, which then shows Re-record and Send.
# - Re-record: stops the recorder if it is recording, clears the recording, records again.
# - Send: clicks "Send recording".
# A new reply re-renders the panel, which puts every row back to Record.
# `window.pfttRecordAgain()` (the "🎤 Record again" button) records without a phrase.
SAY_SCRIPT = """
<script>
(() => {
  const MIC_ID = %s, SEND_ID = %s, ATTR = %s;
  const REC = %s, RE = %s, SEND = %s;
  const visible = (el) => el && el.offsetParent !== null;
  const mic = () => document.getElementById(MIC_ID);
  const find = (pred) => {
    const root = mic();
    return root ? [...root.querySelectorAll("button")].find((b) => visible(b) && pred(b))
      : undefined;
  };
  const recordButton = () => find((b) => b.classList.contains("record-button"));
  const stopButton = () => find((b) => /(^|\\s)stop-button(\\s|$)/.test(b.className));
  const clearButton = () => find((b) =>
    [b.getAttribute("aria-label"), b.getAttribute("title")].includes("Clear"));
  const waitFor = async (get, ms = 10000) => {
    for (let t = 0; t < ms; t += 100) {
      const el = get();
      if (el) return el;
      await new Promise((r) => setTimeout(r, 100));
    }
    return undefined;
  };
  const mark = (row) => {
    document.querySelectorAll(`[${ATTR}]`).forEach((r) => {
      if (r !== row) r.removeAttribute(ATTR);
    });
    row?.setAttribute(ATTR, "");
  };
  const noRecorder = () => mic()?.scrollIntoView({ behavior: "smooth", block: "center" });
  // Stop and throw away any recording, then start a new one.
  const record = async (row) => {
    if (stopButton()) {
      stopButton().click();
      const clear = await waitFor(clearButton);
      clear?.click();
    } else {
      clearButton()?.click();
    }
    const rec = await waitFor(recordButton, 3000);
    if (!rec) { noRecorder(); return; }
    mark(row);
    rec.click();
  };
  window.pfttRecordAgain = () => {
    mic()?.scrollIntoView({ behavior: "smooth", block: "center" });
    record(null);
  };
  document.addEventListener("click", (ev) => {
    const btn = ev.target.closest && ev.target.closest(`.${REC}, .${RE}, .${SEND}`);
    if (!btn) return;
    const row = btn.closest(".suggestion-row");
    if (btn.closest(`.${SEND}`)) {
      const send = document.getElementById(SEND_ID);
      if (send && !send.disabled) { send.click(); } else { noRecorder(); }
      return;
    }
    record(row);
  });
})();
</script>
""" % tuple(
    json.dumps(v)
    for v in (
        MIC_ELEM_ID, SEND_REC_ELEM_ID, SAY_ACTIVE_ATTR,
        SAY_RECORD_CLASS, SAY_RERECORD_CLASS, SAY_SEND_CLASS,
    )
)


PRACTICE_CHAT_ELEM_ID = "pftt-practice-chat"
REDO_RECORD_ELEM_ID = "pftt-redo-record"
REDO_EDIT_ELEM_ID = "pftt-redo-edit"

# "🎤 Record again" and "✎ Edit" under the user's last message in the Practice chat, while
# it can be taken back: it is the last message, or only the AI's reply follows it. The
# Chatbot cannot hold Gradio buttons, so these are added to the message's button bar (the
# copy button's) and click hidden Gradio buttons (`REDO_*_ELEM_ID`, in ui/practice.py),
# which take the message back. They are put back whenever the chat re-renders.
REDO_SCRIPT = """
<script>
(() => {
  const CHAT_ID = %s, RECORD_ID = %s, EDIT_ID = %s;
  const make = () => {
    const box = document.createElement("div");
    box.className = "pftt-redo";
    box.innerHTML =
      '<button type="button" data-redo="record" title="Take back this reply and record it again">🎤 Record again</button>' +
      '<button type="button" data-redo="edit" title="Take back this reply and edit its text">✎ Edit</button>';
    return box;
  };
  const target = () => {
    const chat = document.getElementById(CHAT_ID);
    if (!chat) return null;
    const rows = [...chat.querySelectorAll(".message-row")];
    let i = rows.length - 1;
    if (i >= 0 && rows[i].classList.contains("bot-row")) i--;
    if (i < 0 || !rows[i].classList.contains("user-row")) return null;
    // The button bar under the user's last message is the last right-hand bar.
    const bars = chat.querySelectorAll(".message-buttons-right");
    const bar = bars[bars.length - 1];
    if (bar && rows[i].compareDocumentPosition(bar) & Node.DOCUMENT_POSITION_FOLLOWING) {
      return { el: bar, inside: true };
    }
    return { el: rows[i], inside: false };
  };
  const update = () => {
    const t = target();
    const want = t && (t.inside ? t.el.querySelector(":scope > .pftt-redo")
      : (t.el.nextElementSibling?.classList.contains("pftt-redo") ? t.el.nextElementSibling : null));
    document.querySelectorAll(".pftt-redo").forEach((b) => { if (b !== want) b.remove(); });
    if (!t || want) return;
    if (t.inside) t.el.appendChild(make()); else t.el.after(make());
  };
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest && ev.target.closest(".pftt-redo button[data-redo]");
    if (!b) return;
    const id = b.dataset.redo === "record" ? RECORD_ID : EDIT_ID;
    document.getElementById(id)?.click();
  });
  let queued = false;
  const schedule = () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; update(); });
  };
  const start = () => {
    update();
    new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true });
  };
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
})();
</script>
""" % tuple(json.dumps(v) for v in (PRACTICE_CHAT_ELEM_ID, REDO_RECORD_ELEM_ID, REDO_EDIT_ELEM_ID))


# A chat message's "Copy message" button copies the message's text, not its HTML.
#
# The messages are HTML (render.py), and Gradio copies a message's content as it is. So
# the click is caught first, and the message's Thai, romanisation and English are copied
# one per line; corrections, labels and the 🎤 mark are left out. A message without those
# parts (an error) is copied as it reads on the page.
COPY_TEXT_SCRIPT = """
<script>
(() => {
  const LABELS = ["Copy message", "Copied message"];
  const isCopy = (b) => LABELS.includes(b.getAttribute("aria-label")) ||
    LABELS.includes(b.getAttribute("title"));
  // The message a button bar belongs to: its row, or the last row before it.
  const messageOf = (btn) => {
    const own = btn.closest(".message-row");
    if (own) return own;
    const chat = btn.closest(".practice-chat");
    let found = null;
    chat?.querySelectorAll(".message-row").forEach((row) => {
      if (row.compareDocumentPosition(btn) & Node.DOCUMENT_POSITION_FOLLOWING) found = row;
    });
    return found;
  };
  const plainText = (row) => {
    const parts = [...row.querySelectorAll(".thai, .romanisation, .english")]
      .filter((el) => !el.closest(".correction"))
      .map((el) => {
        const copy = el.cloneNode(true);
        copy.querySelectorAll(".spoken").forEach((m) => m.remove());
        return copy.textContent.replace(/\\s+/g, " ").trim();
      })
      .filter(Boolean);
    if (parts.length) return parts.join("\\n");
    const content = row.querySelector(".prose, .md") || row;
    return content.innerText.trim();
  };
  const write = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const area = document.createElement("textarea");
      area.value = text;
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
  };
  document.addEventListener("click", (ev) => {
    const btn = ev.target.closest && ev.target.closest(".practice-chat button");
    if (!btn || !isCopy(btn) || !btn.closest(".message-buttons")) return;
    const row = messageOf(btn);
    if (!row) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    write(plainText(row));
    // Gradio's own "copied" tick no longer shows: flash the button instead.
    btn.classList.add("pftt-copied");
    setTimeout(() => btn.classList.remove("pftt-copied"), 1200);
  }, true);
})();
</script>
"""


def speed_buttons_html() -> str:
    """The playback-speed buttons shown under a player; `SPEED_SCRIPT` makes them work."""
    buttons = "".join(
        f'<button type="button" data-rate="{rate:g}">{rate:g}×</button>'
        for rate in PLAYBACK_RATES
    )
    return f'<div class="pftt-speed"><span>Playback speed</span>{buttons}</div>'


def appearance() -> dict[str, str]:
    """The page CSS and `<head>` additions."""
    return {
        "css": load_package_text("ui/styles.css"),
        "head": FONTS_HEAD + PLAY_BUTTON_SCRIPT + SPEED_SCRIPT + MIC_PERMISSION_SCRIPT
        + SAY_SCRIPT + REDO_SCRIPT + COPY_TEXT_SCRIPT,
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


# The status line (API keys, Drive, database path) is hidden until the "Status" button is
# clicked; the class on <body> shows it (see styles.css). Warnings are always shown.
STATUS_SHOWN_CLASS = "pftt-status-shown"
TOGGLE_STATUS_JS = f"""
() => {{
  document.body.classList.toggle({json.dumps(STATUS_SHOWN_CLASS)});
}}
"""


def build_ui(config: Config, storage: Any = None, tts: Any = None) -> gr.Blocks:
    """Build the whole app. Call `launch_kwargs(demo)` for the extra `launch()` arguments."""
    import gradio as gr

    blocks_kwargs, launch_extra = _split_appearance(gr)
    with gr.Blocks(title=TITLE, **blocks_kwargs) as demo:
        gr.Markdown(f"# {TITLE}")
        settings_btn = None
        with gr.Row(equal_height=True, elem_classes=["top-bar"]):
            if storage is not None:
                settings_btn = gr.Button(
                    "☰ Settings", size="sm", scale=0, min_width=110,
                    elem_classes=["settings-toggle"],
                )
            gr.Button(
                "ⓘ Status", size="sm", scale=0, min_width=100,
                elem_classes=["status-toggle"],
            ).click(None, js=TOGGLE_STATUS_JS, queue=False)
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
                    demo.load(**practice.settings_load).then(**practice.settings_apply)
                    if settings_btn is not None:
                        practice.wire_settings_toggle(settings_btn)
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
                    # Anki styles saved on the Generate tab (or before a reload) too.
                    vocab_tab.select(**vocabulary.styles_refresh)
            with gr.Tab("Generate", id="generate") as generate_tab:
                practice = getattr(demo, "practice", None)
                if practice is None:
                    gr.Markdown("Generating cards needs the database.")
                else:
                    from phra_farang_thai_tutor.ui.generate import build_generate_tab

                    demo.generate = build_generate_tab(  # type: ignore[attr-defined]
                        config, tts, practice, generate_tab
                    )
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
