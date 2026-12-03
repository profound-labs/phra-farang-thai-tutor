# Tasks: Phra Farang Thai Tutor

PRD: `tasks/2026-11-26-192550-prd---phra-farang-thai-tutor.md`

## Relevant Files

Package (`src/phra_farang_thai_tutor/`):

- `pyproject.toml` - Package metadata, dependencies, the `phra-farang-thai-tutor` console script, pytest and pyright config. Build backend: hatchling.
- `src/phra_farang_thai_tutor/__init__.py` - The package version.
- `src/phra_farang_thai_tutor/__main__.py` - `python -m phra_farang_thai_tutor` → `app.main()`.
- `src/phra_farang_thai_tutor/app.py` - `main()`: load config, set up storage, TTS and the UI, then launch (local vs Colab).
- `src/phra_farang_thai_tutor/settings.py` - Every user-tunable constant: model lists, TTS models and voices, paths, Typhoon parameters, Anki IDs, server settings.
- `src/phra_farang_thai_tutor/config.py` - Colab detection, `.env` loading, secrets, the data directory and Drive mount, the `Config` dataclass.
- `src/phra_farang_thai_tutor/storage.py` - The SQLite schema, migrations (`MIGRATIONS` hook), and the `Storage` class with its create/read/update/delete (CRUD) methods. `get_preferences`/`set_preferences` store the Practice settings as JSON values in the `preferences` table. Seeding renames a custom type that clashes with a built-in to "<name> (custom)", and demotes built-ins removed from the data file to custom types.
- `src/phra_farang_thai_tutor/resources.py` - `load_text(name)` and `load_toml(name)` helpers over `importlib.resources`, for the files in `data/`; `load_package_text` for other package files (`ui/styles.css`).
- `src/phra_farang_thai_tutor/prompts.py` - Builds system prompts from the data files: `builtin_conversation_types`, `partner_choices`/`level_choices` (`(label, key)` pairs), `render_scenario` (fills only the three placeholders, keeps other braces), `build_system_prompt` (accepts keys or labels), `OPENING_INSTRUCTION`, `USER_ROLE`.
- `src/phra_farang_thai_tutor/models.py` - Pydantic models: `TurnResult`, `Correction`, `Suggestion`, `Keyword`, `ChatMessage`, `VocabEntry`.
- `src/phra_farang_thai_tutor/llm/__init__.py` - Exports `generate_turn`, `LLMError` and `friendly_error`.
- `src/phra_farang_thai_tutor/llm/base.py` - `LLMError`, the provider interface, `generate_turn` (sends to the right provider, retries).
- `src/phra_farang_thai_tutor/llm/parsing.py` - `parse_json_lenient`, `validate_turn`.
- `src/phra_farang_thai_tutor/llm/gemini.py` - The Gemini provider (google-genai, structured output, audio input). The client uses `settings.GEMINI_API_VERSION = "v1beta"`: google-genai 3.x defaults to `v1`, which rejects system instructions.
- `src/phra_farang_thai_tutor/llm/typhoon.py` - The Typhoon provider (OpenAI client, history trimming).
- `src/phra_farang_thai_tutor/speech.py` - Typhoon ASR transcription, `allowed_asr_methods`.
- `src/phra_farang_thai_tutor/tts.py` - `TTSManager`: lazy PyThaiTTS loading, audio cache, speed.
- `src/phra_farang_thai_tutor/vocab.py` - `keyword_to_vocab`, `merge_changes`/`merge_into_existing` (fill only empty fields), `ensure_audio` (paths relative to the data dir), `table_rows`, and `VocabService` (save a keyword, update an existing entry, save from the form with audio regenerated when the Thai changes, `audio_for`).
- `src/phra_farang_thai_tutor/export.py` - Anki `.apkg` (genanki: fixed model/deck ids, GUID from the Thai, HTML-escaped fields, `[sound:]` audio, missing audio made by a resolver or listed as a warning) and CSV export (`utf-8-sig`), plus `export_path`.
- `src/phra_farang_thai_tutor/session.py` - Conversation state, `start_conversation`, `send_text`, `load_conversation_state`. Re-sending the text of a failed request retries the stored user message instead of storing it again. The logic the Practice tab and History tab share, kept out of the UI so it can be tested.
- `src/phra_farang_thai_tutor/ui/__init__.py` - `build_ui(config, storage, tts)`, which puts the tabs together; the top bar (the ☰ Settings toggle, then the status line); a `<head>` script that renames the chat's "Like" button to "Play this reply"; `launch_kwargs`, which passes `css`/`head` to `launch()` on Gradio 6 (they go to `Blocks()` on Gradio 5).
- `src/phra_farang_thai_tutor/ui/render.py` - `render_turn_html`, `render_chat`, `render_suggestion_html`, `render_keyword_html` (HTML escaping, toggles).
- `src/phra_farang_thai_tutor/ui/practice.py` - The Practice tab. `PracticeHandlers` holds the logic (provider selection, new conversation, send) without Gradio components; `build_practice_tab` lays out the tab and returns a `PracticeTab` with the components other tabs need. A provider without a key is labelled "(no API key)" and selecting it is reverted with a warning (Gradio dropdowns can't disable a single choice). Errors go to an error panel under the chat that stays until closed and has a copy button, and are logged to the console. Defaults: `settings.DEFAULT_CONVERSATION_TYPE` (paying respects) and `DEFAULT_PARTNER` (senior monk). The settings are restored from `preferences` at build time and on page load (`PracticeTab.page_load`), validated against what is available now, and saved on every change; `tts_model` uses `.input`, so a restored voice is not reset. Keyword rows have Save and, for a word already in the bank whose keyword would fill empty fields, Update existing The History tab reuses `turn_panel` and `play` (exposed on `PracticeTab`), `chat_component` and `build_error_panel`.
- `src/phra_farang_thai_tutor/ui/vocabulary.py` - The Vocabulary tab: `VocabularyHandlers` (table, filters, form, save, delete, play) and `build_vocabulary_tab`, which uses the Practice tab's TTS model and voice; the table refreshes when the tab is opened. The Export section (all entries or the current filter) writes to `exports/` and offers a download.
- `src/phra_farang_thai_tutor/ui/history.py` - The History tab: `HistoryHandlers` (list, open, rename, delete) and `build_history_tab`: the conversation table (rows identified by their id column), a read-only chat, a reply selector with play buttons, suggestions and keyword Save buttons (the Practice tab's `turn_panel`), and Continue, which loads the conversation into the Practice tab. A request that fails outright in `start_conversation` leaves no empty conversation; `load_conversation_state` replaces a deleted type with `settings.FALLBACK_CONVERSATION_TYPE`; the Practice tab refuses to send into a deleted conversation.
- `src/phra_farang_thai_tutor/ui/conversation_types.py` - The Conversation types tab: `ConversationTypeHandlers` and `build_conversation_types_tab` (list with built-ins marked 🔒, form, New/Save/Copy/Delete, placeholder help); changes refresh the Practice tab's type dropdown.
- `src/phra_farang_thai_tutor/ui/styles.css` - The Thai font, correction box and keyword rows.
- `src/phra_farang_thai_tutor/data/conversation_types.toml` - The 5 built-in conversation types (name, description, scenario prompt).
- `src/phra_farang_thai_tutor/data/prompts/base_rules.md` - The user's role, the monastic register, Vinaya suitability.
- `src/phra_farang_thai_tutor/data/prompts/partners.toml` - The descriptions of the senior monk, junior monk and lay supporter.
- `src/phra_farang_thai_tutor/data/prompts/levels.toml` - The descriptions of Beginner, Intermediate and Advanced.
- `src/phra_farang_thai_tutor/data/prompts/transliteration_rules.md` - The condensed Jayasaro scheme plus tone marks. Where the resource's table and word list disagree, it follows the table (`ua`, `au`), except `āi` for อาย (the table's `aī` looks like a typo) and `ō` for โอ (as in the word list), and finals are written k/t/p.
- `src/phra_farang_thai_tutor/data/prompts/output_format.md` - The JSON reply schema and an example.

Other:

- `notebooks/phra-farang-thai-tutor.ipynb` - The two-cell Colab launcher (pip install from GitHub, then `main()`).
- `tests/conftest.py` - Fixtures: `clean_env` (also runs in an empty cwd), a temporary data dir, a fresh `Storage` (`storage`), fake Gemini, OpenAI and TTS clients, and an env-var cleaner.
- `tests/test_config.py`, `tests/test_storage.py`, `tests/test_resources.py`, `tests/test_prompts.py`, `tests/test_llm_parsing.py`, `tests/test_llm_base.py`, `tests/test_llm_gemini.py`, `tests/test_llm_typhoon.py`, `tests/test_speech.py`, `tests/test_tts.py`, `tests/test_vocab.py`, `tests/test_session.py`, `tests/test_render.py`, `tests/test_practice.py`, `tests/test_vocabulary_ui.py`, `tests/test_history_ui.py`, `tests/test_conversation_types_ui.py`, `tests/test_export.py` - Unit tests, one file per module.
- `tests/test_prompts.py` - Every built-in type × partner × level renders; placeholders, stray braces, section order, the Typhoon suffix, NFC data files, the output-format example is valid JSON with every key.
- `tests/test_resources.py` - Every packaged data file loads.
- `resources/transliteration.md` - Ajahn Jayasaro's full scheme. The source for `transliteration_rules.md`; not shipped in the package.
- `README.md` - Setup and usage locally and on Colab, the Open-in-Colab badge, the tabs, data storage, Anki export and import, development, credits.
- `tasks/2026-11-26-192550-prd---phra-farang-thai-tutor.md` - The PRD; requirements updated to the current defaults, with status notes on the open questions.
- `LICENSE` - The MIT License.
- `.gitignore` - `.venv/`, `.env`, `__pycache__/`, `dist/`, local data and exports.

### Notes

- **Layout:** `src/` layout; install for development with `pip install -e ".[dev]"`. The `dev` extra holds pytest and, optionally, ruff.
- **Run tests** with `python -m pytest`. Tests must never call a real API or download a TTS model. Pass fakes into the code, or monkeypatch the client factories.
- **Importing has no side effects.** Importing any module must not mount Drive, launch the UI, download models or create clients. All of that happens in `app.main()` or lazily on first use.
- **Heavy imports** (`pythaitts`, `librosa`, `genanki`, `google.genai`, `openai`) go inside the functions that use them, so `import phra_farang_thai_tutor` stays fast and the tests can fake them.
- **On Colab, the app runs in the notebook kernel.** It is imported and `main()` is called; it is never run as `!python …`, because `userdata.get` and Drive only work in the kernel (PRD 4.0-P5).
- **Dependency ranges** must accept the versions Colab already has (numpy, pydantic, possibly gradio), so installing from the notebook doesn't force a runtime restart.
- After each top-level task, the app must start (`phra-farang-thai-tutor`) and `python -m pytest` must pass.
- In zsh with `noclobber`, write files with `>|`. The first full `pip install` downloads ONNX/TTS dependencies; check `df -h .` beforehand.

## Instructions for Completing Tasks

**IMPORTANT:** As you complete each task, you must check it off in this markdown file by changing `- [ ]` to `- [x]`. This helps track progress and ensures you don't skip any steps.

Example:
- `- [ ] 1.1 Read file` → `- [x] 1.1 Read file` (after completing)

Update the file after completing each sub-task, not just after completing an entire parent task.

## Tasks

### 1.0 Package skeleton, environment and Colab launcher

**Depends on:** nothing.

**Specs:**
- `pyproject.toml`:
  - `name = "phra-farang-thai-tutor"`, `requires-python = ">=3.11"`
  - dependencies: `gradio>=5`, `google-genai`, `openai>=1`, `pythaitts`, `genanki`, `numpy`, `soundfile`, `librosa`, `pydantic>=2`, each with a lower bound only, unless Colab conflicts
  - `[project.scripts] phra-farang-thai-tutor = "phra_farang_thai_tutor.app:main"`
  - `[project.optional-dependencies] dev = ["pytest"]`
  - `[tool.pytest.ini_options] testpaths = ["tests"]`
  - hatchling includes `data/**` and `ui/styles.css` in the wheel automatically, because they sit inside the package directory
- `settings.py` holds the constants:
  - `GEMINI_MODELS`, `TYPHOON_MODELS`
  - `TYPHOON_BASE_URL = "https://api.opentyphoon.ai/v1"`, `TYPHOON_ASR_MODEL = "typhoon-asr-realtime"`
  - `TYPHOON_MAX_TOKENS = 2048`, `TYPHOON_PROMPT_BUDGET_CHARS`, `TYPHOON_SAMPLING = {"temperature": 0.6, "top_p": 0.95, "repetition_penalty": 1.05}`
  - `TTS_MODELS`, a dict from model name to `{"voices": [...], "sample_rate": int}`; single-voice models use `voices=[None]`
  - `DEFAULT_TTS_MODEL = "fastthaig2p"`, `DEFAULT_VOICE = "thai_som"`
  - `DRIVE_MOUNT = "/content/drive"`, `DRIVE_FOLDER = "PhraFarangThaiTutor"`, `LOCAL_DATA_DIR = "pftt-data"` (relative to the folder the app is started from), `DB_FILENAME`
  - `DEFAULT_LEVEL`
  - `SERVER_NAME = "127.0.0.1"`, `SERVER_PORT = 7860`, `COLAB_SHARE = True`
  - `ANKI_MODEL_ID`, `ANKI_DECK_ID`, `ANKI_DECK_NAME`
  - `GITHUB_REPO = "profound-labs/phra-farang-thai-tutor"`
- `config.py`:
  - `is_colab() -> bool`
  - `get_secret(name, aliases=()) -> str | None`: on Colab, `google.colab.userdata.get` with every exception caught; then `os.environ`
  - `resolve_data_dir(in_colab, mount_drive, drive_mounter=None) -> (Path, drive_ok, warnings)`. The `drive_mounter` parameter can be replaced in tests.
  - `@dataclass Config(in_colab, gemini_key, typhoon_key, hf_token, data_dir, drive_ok, warnings)`, with `db_path`, `audio_dir` and `exports_dir` properties
  - `load_config(mount_drive=True) -> Config`, which first loads `./.env` if present (without overriding variables already set), and sets `os.environ["HF_TOKEN"]` when the token is found
- `app.main(mount_drive: bool = True, share: bool | None = None)`: `load_config()` → `Storage` → `TTSManager` → `build_ui()` → `demo.launch(...)`.
  - **Colab:** `share=COLAB_SHARE`, `debug=True`, so the cell keeps running and shows logs.
  - **Local:** `server_name`/`server_port`.
- `notebooks/colab.ipynb`:
  - a Markdown cell with instructions (add the `GEMINI_API_KEY` / `OPENTYPHOON_API_KEY` / optional `HF_TOKEN` secrets with notebook access on; allow Drive when asked)
  - cell 1: `!pip install -q "git+https://github.com/profound-labs/phra-farang-thai-tutor@main"`
  - cell 2: `from phra_farang_thai_tutor.app import main` and then `main()`

- [x] 1.1 Create the `src/phra_farang_thai_tutor/` package with `__init__.py` (holding `__version__`), `__main__.py`, `pyproject.toml`, `.gitignore`, and empty `data/`, `data/prompts/`, `llm/` and `ui/` directories (with `__init__.py` files where they are packages).
- [x] 1.2 Write `settings.py` with all the constants listed above. Generate the two Anki IDs once with `random.randrange(1 << 30, 1 << 31)` and hard-code them.
- [x] 1.3 Write `config.py`: `is_colab`, `get_secret` (`OPENTYPHOON_API_KEY` also accepts `TYPHOON_API_KEY`), `resolve_data_dir`, `Config` and `load_config`.
  - **Drive:** on Colab, mount Drive and use `MyDrive/PhraFarangThaiTutor/`. If mounting fails, use `/content/PhraFarangThaiTutor/` and add a warning that data won't persist.
  - **Local:** use `LOCAL_DATA_DIR`.
  - **Folders:** create `audio/` and `exports/`.
  - **No keys:** if neither LLM key is found, add a warning explaining how to set one locally and on Colab.
- [x] 1.4 Write `resources.py`: `load_text(relpath)` and `load_toml(relpath)`, using `importlib.resources.files("phra_farang_thai_tutor") / "data" / relpath` and `tomllib`.
- [x] 1.5 Write a minimal `ui/__init__.py` `build_ui(config, storage=None, tts=None)`: `gr.Blocks` with the title, `styles.css` loaded via `resources`, a Google Fonts `<link>` for Sarabun/Noto Sans Thai in `head`, a status bar (which providers have keys, the DB path, the Drive status, warnings), and empty Practice, Vocabulary, History and Conversation types tabs.
- [x] 1.6 Write `app.main()` with the local and Colab launch branches. Check that both `phra-farang-thai-tutor` and `python -m phra_farang_thai_tutor` work.
- [x] 1.7 Create `notebooks/colab.ipynb` (valid nbformat 4 JSON with the Markdown cell and the two code cells) and a first `README.md` with the Open-in-Colab badge: `https://colab.research.google.com/github/profound-labs/phra-farang-thai-tutor/blob/main/notebooks/colab.ipynb`.
- [x] 1.8 Write `tests/conftest.py` (`tmp_data_dir`, `clean_env`) and `tests/test_config.py`:
  - `get_secret` with an env var and with an alias; a missing key returns None
  - `resolve_data_dir` locally with a tmp path, and in Colab mode with a fake mounter, both when it succeeds and when it fails (fallback plus warning)
  - `HF_TOKEN` is exported
  - `.env` parsing; keys and the data dir are read from `.env`; the environment overrides `.env`
  - importing the package has no side effects (no Drive, no gradio launch)
- [x] 1.9 Add `tests/test_resources.py`, checking that every expected data file loads. Mark it xfail until 3.0 adds the files, or add placeholder files now.
- [x] 1.10 Check: create a venv, `pip install -e ".[dev]"`, `python -m pytest` passes, and the app opens with a correct status bar. Check the disk space first (see Notes).

### 2.0 SQLite storage layer (`storage.py`)

**Depends on:** 1.0 (`Config.db_path`).

**Specs:**
- `SCHEMA_VERSION = 1`, stored in `PRAGMA user_version`.
- Tables (PRD 4.2-14):
  - `vocabulary`: `id INTEGER PK`, `thai TEXT NOT NULL UNIQUE`, `romanisation`, `english`, `part_of_speech`, `is_monastic_term INTEGER DEFAULT 0`, `example_thai`, `example_english`, `conversation_type`, `tags`, `audio_path` (relative to the data dir), `created_at`, `updated_at`
  - `conversation_types`: `id`, `name UNIQUE`, `description`, `system_prompt`, `is_builtin INTEGER`, `created_at`
  - `conversations`: `id`, `title`, `conversation_type_id`, `partner_role`, `level`, `provider`, `model`, `created_at`, `updated_at`
  - `messages`: `id`, `conversation_id` (foreign key, `ON DELETE CASCADE`), `role` (`user`/`assistant`), `content_json`, `user_text`, `transcript`, `provider`, `model`, `created_at`
- Times are stored as ISO-8601 UTC strings.
- `Storage(db_path)`:
  - a new connection for each operation, through the `_conn()` context manager, with `foreign_keys=ON`, `row_factory=sqlite3.Row`, and a commit on exit
  - a `threading.Lock` around writes
  - the default journal mode, no WAL (Drive's FUSE mount)
- Methods return plain `dict`s.

- [x] 2.1 Write `Storage.__init__` and `migrate()`, with tables created if missing, the version read and set, and a hook for future migrations.
- [x] 2.2 Write the conversation-type methods:
  - `list_conversation_types()`
  - `get_conversation_type(id)`
  - `create_conversation_type(name, description, system_prompt)`
  - `update_conversation_type(id, ...)` and `delete_conversation_type(id)`, both refusing built-in types with `ValueError`
  - `copy_conversation_type(id, new_name)`
- [x] 2.3 Write `seed_builtin_types(builtins: list[dict])`, which adds or updates the built-ins by name each time the app starts. Custom types are left untouched.
- [x] 2.4 Write the conversation and message methods:
  - `create_conversation`
  - `update_conversation` (title/provider/model, also setting `updated_at`)
  - `list_conversations()`, newest first
  - `get_conversation`
  - `delete_conversation`
  - `add_message(...) -> id`
  - `update_message_transcript(id, transcript)`
  - `list_messages(conversation_id)`
- [x] 2.5 Write the vocabulary methods:
  - `find_vocab_by_thai`
  - `add_vocab(entry) -> (id, created)`
  - `update_vocab(id, fields)`
  - `delete_vocab(id)`
  - `list_vocab(search=None, tag=None, monastic_only=False)`
  - `list_tags()`
- [x] 2.6 Connect `Storage` in `app.main()`: create it, migrate, and seed from `prompts.builtin_conversation_types()` (until 3.0 that returns an empty list).
- [x] 2.7 Write `tests/test_storage.py`:
  - the schema and version are set
  - seeding adds and updates built-ins, and they can't be deleted or edited
  - custom type CRUD and copying
  - deleting a conversation cascades to its messages
  - adding a duplicate vocab entry returns `created=False`
  - the search, tag and monastic filters, and `list_tags`
  - Thai text survives a round trip unchanged

### 3.0 Prompts (`prompts.py`, `data/`)

**Depends on:** 1.0 (`resources.py`). It is tested on its own; 2.0 uses it for seeding.

**Specs:**
- `data/prompts/base_rules.md`: the user is a Western bhikkhu learning Thai; stay in role; the monastic register (the user uses อาตมา/ผม and เจริญพร; lay-register words from the user are corrected); content suitable under the Vinaya; the Thai Forest tradition by default (PRD 4.4-24).
- `data/prompts/partners.toml`: `[senior_monk]`, `[junior_monk]`, `[lay_supporter]`, each with `label` and `description` (the role and the register it uses: นิมนต์, ถวาย, หลวงพ่อ/ท่าน/พระคุณเจ้า, ครับ/ค่ะ for lay people).
- `data/prompts/levels.toml`: `[beginner]`, `[intermediate]`, `[advanced]`, each with `label` and `description` (PRD 4.4-25).
- `data/conversation_types.toml`: an array `[[type]]` of `name`, `description`, `scenario` for the 5 built-in types (PRD 4.3-17). Scenarios may use `{partner}`, `{level}` and `{user_role}`.
- `data/prompts/transliteration_rules.md`: roughly 60–100 lines condensed from `resources/transliteration.md`, containing:
  - the consonant and vowel table
  - the tone-mark rules (mid unmarked, low grave, falling circumflex, high acute, rising caron; macron first, then the tone mark; NFC)
  - about 10 worked examples from the resource's word list, with tone marks added
- `data/prompts/output_format.md`: the JSON keys (PRD 4.5-27) and one full example reply in a monastic scenario.
- `prompts.py`:
  - `builtin_conversation_types() -> list[dict]`
  - `partner_choices()`, `level_choices()`, returning the labels for the dropdowns
  - `render_scenario(template, partner_label, level_label)`, using `format_map` with a dict that leaves unknown `{…}` unchanged
  - `build_system_prompt(conv_type, partner, level, provider) -> str`, returning in order: base rules → partner → level → scenario → transliteration → output format, and for `provider == "typhoon"` the suffix "Reply with JSON only, no other text."
  - `OPENING_INSTRUCTION`
  - `USER_ROLE = "a Western bhikkhu (Buddhist monk) learning Thai"`
  - files are loaded once (`functools.cache`)

- [x] 3.1 Write `base_rules.md`, `partners.toml` and `levels.toml`, following PRD 4.4, with concrete register examples.
- [x] 3.2 Write `conversation_types.toml` for the 5 types: Pindapāta; greeting and paying respects to a senior monk; a lay supporter's invitation (dāna, chanting, house blessing); daily monastery chores; free conversation.
- [x] 3.3 Write `transliteration_rules.md` from `resources/transliteration.md`. Check each worked example against the resource's table, and add the tone marks.
- [x] 3.4 Write `output_format.md`. Its example romanisation must follow `transliteration_rules.md`.
- [x] 3.5 Write `prompts.py` as specified, and connect seeding in `app.main()`.
- [x] 3.6 Write `tests/test_prompts.py`:
  - every built-in type renders for every partner × level
  - custom placeholders are filled, and stray braces are kept
  - the base rules, transliteration and output format are present for custom types too
  - the Typhoon suffix appears only for Typhoon
  - the TOML files have every required key

  Complete `tests/test_resources.py`.

### 4.0 Models and LLM providers (`models.py`, `llm/`)

**Depends on:** 3.0 (system prompt), 1.0 (keys, settings).

**Specs:**
- `models.py` (pydantic v2):
  - `Correction`, `Suggestion`, `Keyword`, `TurnResult` (fields as in PRD 4.5-27; lists default to empty, `user_transcript=""`)
  - `ChatMessage(role: Literal["user","assistant"], text: str)`
  - a validator that NFC-normalises every `str` field
- History sent to providers: user turns are the user's text or transcript; assistant turns are `reply_thai` only.
- `llm/base.py`:
  - `class LLMError(Exception)` with `kind` (`rate_limit|auth|network|bad_response|unsupported|other`), `user_message` and `raw_text`
  - `Provider` protocol: `generate(model, system_prompt, history, user_text, audio_path, retry_hint) -> str | dict`
  - `generate_turn(provider_name, model, system_prompt, history, user_text=None, audio_path=None, keys=...) -> TurnResult`: pick the provider → parse and validate → on `bad_response`, retry once with `retry_hint="Your last reply was not valid JSON. Reply again with JSON only."` → if that fails too, raise with `raw_text`
  - `friendly_error(err, other_provider_available) -> str`; a 429 suggests switching provider (PRD 4.5-30)
- `llm/parsing.py`:
  - `parse_json_lenient(text) -> dict`: strip code fences, then `json.loads`, then try from the first `{` to the last `}`, otherwise raise `ValueError`
  - `validate_turn(data) -> TurnResult`, which wraps `ValidationError` as `LLMError(bad_response)`
- `llm/gemini.py`:
  - `make_client(key)`, which can be replaced in tests and is cached by key
  - `generate_content(model=..., contents=[types.Content(role="user"|"model", parts=[...])], config=types.GenerateContentConfig(system_instruction=..., response_mime_type="application/json", response_schema=TurnResult))`
  - audio is sent as `types.Part.from_bytes(data=..., mime_type="audio/wav")` together with the text "Transcribe what I said into user_transcript, then reply."
  - prefer `response.parsed`, falling back to `parse_json_lenient(response.text)`
  - errors: `google.genai.errors.APIError.code` (429 → rate_limit, 401/403 → auth)
- `llm/typhoon.py`:
  - `make_client(key)` = `OpenAI(api_key=key, base_url=TYPHOON_BASE_URL)`
  - `chat.completions.create(model=..., messages=..., max_tokens=TYPHOON_MAX_TOKENS, temperature=..., top_p=..., extra_body={"repetition_penalty": ...})`
  - `trim_history(system_prompt, history, budget_chars)` keeps the most recent turns that fit
  - `audio_path` raises `LLMError(unsupported)`
  - the system prompt alone is about 13–14k characters (~4k tokens), almost all of `TYPHOON_PROMPT_BUDGET_CHARS = 14000`; when writing `trim_history`, budget the history separately from the system prompt (or count tokens more realistically), so a few turns of history always fit (PRD Open Question 1b)
  - errors: `openai.RateLimitError` → rate_limit, `openai.AuthenticationError` → auth, `openai.APIConnectionError` → network

- [x] 4.1 Write `models.py` with NFC normalisation.
- [x] 4.2 Write `llm/parsing.py`, with `tests/test_llm_parsing.py` (code fences, text before the JSON, nested braces, invalid input, validation errors, NFC).
- [x] 4.3 Write `llm/base.py` (`LLMError`, `generate_turn` with retry, `friendly_error`).
- [x] 4.4 Write `llm/gemini.py`, with `tests/test_llm_gemini.py`: a fake client records `generate_content` calls; check the history roles, the system instruction, `response_schema`, the audio part, the `parsed` and text fallback, and the error mapping.
- [x] 4.5 Write `llm/typhoon.py`, with `tests/test_llm_typhoon.py`: a fake OpenAI client; check `max_tokens`, `extra_body`, the message order, trimming (keeps the latest turns, always keeps the system prompt), `audio_path` refused, and the error mapping.
- [x] 4.6 Add to `tests/test_llm_parsing.py` (or `test_llm_base.py`): `generate_turn` retries once and then succeeds; it fails after two bad replies with `raw_text` set; `friendly_error` includes the other-provider hint for a rate limit.

### 5.0 Session logic and Practice tab: text conversation (`session.py`, `ui/render.py`, `ui/practice.py`)

**Depends on:** 2.0, 3.0, 4.0.

**Specs:**
- `session.py`:
  - `@dataclass SessionState(conversation_id: int | None, conv_type: dict, partner, level, history: list[ChatMessage], turns: list[dict], last_turn: TurnResult | None)`. A turn dict is `{"role", "text", "transcript", "result": TurnResult | None, "error": str | None, "raw_text": str | None, "message_id"}`.
  - `start_conversation(storage, conv_type, partner, level, provider, model, keys, llm=generate_turn) -> SessionState`: create the conversation row (title `"{type} — {partner} — {YYYY-MM-DD HH:MM}"`), call the LLM with `OPENING_INSTRUCTION` (not stored as a user message), and store the assistant message (`content_json=result.model_dump_json()`) (PRD 4.4-26).
  - `send_text(state, storage, text, provider, model, keys, llm=...) -> SessionState`: store the user message first (PRD 4.5-30), then call the LLM and store the reply with its provider and model. On a `bad_response`, add a turn with `raw_text` and `error`; on any other `LLMError`, re-raise so the UI can show it and keep the text.
  - `llm` is a parameter, so tests can pass a fake.
- `ui/render.py`:
  - `render_turn_html(turn, show_rom, show_en) -> str`: the Thai in `<div class="thai">`, then the romanisation and English (each left out when its toggle is off), then corrections in `<div class="correction">`, labelled "Register" when the explanation mentions register
  - every model text goes through `html.escape`
  - `render_chat(turns, show_rom, show_en) -> list[dict]` for `gr.Chatbot(type="messages")`
- `ui/practice.py`:
  - the settings column: provider (a choice without a key is labelled "(no API key)" and can't be selected), model (changes with the provider), conversation type, partner, level, show romanisation, show English
  - the default provider is the first one with a key (PRD 4.1-5)
  - the chat, the input box, **Send** and **New conversation**
  - a latest-turn panel via `@gr.render(inputs=[state])`: suggested replies as buttons that fill the input box (PRD 4.8-42); keyword rows with **Save** buttons (disabled until 8.0)
  - `gr.State(SessionState)`; an `LLMError` is shown with `gr.Warning(friendly_error(...))` and the input is kept

- [x] 5.1 Write `session.py` (`SessionState`, `start_conversation`, `send_text`), with `tests/test_session.py` using a fake LLM and a tmp `Storage`: the opening turn is stored as assistant only; the user message is stored even when the LLM raises; a bad response gives a raw-text turn; the provider and model are recorded on each message.
- [x] 5.2 Write `ui/render.py`, with `tests/test_render.py`: the toggles leave out sections, HTML is escaped, the register label appears.
- [x] 5.3 Build the `ui/practice.py` settings column, with provider → model linking and the default-provider rule.
- [x] 5.4 Connect New conversation, Send and the toggles (re-render from `state.turns`) to `session.py`. Changing the type, partner or level does not restart a conversation; the user clicks New conversation.
- [x] 5.5 Build the latest-turn panel with `@gr.render`, with the suggestion buttons filling the input box.
- [x] 5.6 Write `ui/styles.css` (Thai font and size, correction box, keyword rows), and check the layout at a narrow width.
- [x] 5.7 Manual check: a 5-turn text conversation with each provider (where a key is available); the toggles work; rows appear in the DB; an invalid key shows a readable warning.

### 6.0 Text-to-speech (`tts.py`)

**Depends on:** 1.0 (`HF_TOKEN`, `audio_dir`, `TTS_MODELS`), 5.0 (where to put the play buttons).

**Specs:**
- `TTSManager(audio_dir, loader=None)`:
  - `_models: dict[str, Any]` with a `threading.Lock`
  - `_load(name)`, which by default runs `from pythaitts import TTS; return TTS(pretrained=name)`; `loader` can be replaced in tests
  - `synthesize(text, model, voice, speed=1.0) -> Path`
  - `cache_path(text, model, voice, speed) -> Path` = `audio/<sha1(f"{model}|{voice}|{speed:.2f}|{text}")>.wav`; if the file exists, return it without synthesising
- Synthesis:
  - `tts.tts(text, speaker_idx=voice, return_type="waveform")`, leaving out `speaker_idx` when `voice is None`
  - if `speed != 1.0`, `librosa.effects.time_stretch(wave.astype(float32), rate=speed)`
  - write with `soundfile.write(path, wave, TTS_MODELS[model]["sample_rate"])`
- UI controls (in `ui/practice.py`): `tts_model`, `voice` (changes with the model), `speed` slider (0.5–1.5, step 0.1, default 1.0), `autoplay` checkbox (default on).
- One `gr.Audio(interactive=False)` "Now playing" player; its `autoplay` follows the checkbox.
- First load shows `gr.Info("Loading TTS model … (first use downloads it)")`. Errors appear with `gr.Warning` and never crash the app.

- [x] 6.1 Write `tts.py` as specified. When implementing, check the voice names against the PyThaiTTS README and correct `settings.TTS_MODELS` if they differ.
- [x] 6.2 Write `tests/test_tts.py` with a fake loader: the cache path is reused without a second synthesis; the key changes with speed and voice; `speaker_idx` is left out for single-voice models; the model is loaded once across threads; time-stretch is called only when speed is not 1.0 (monkeypatch it).
- [x] 6.3 Add the TTS controls to the Practice settings, with model → voice linking.
- [x] 6.4 Autoplay: after each new AI turn, synthesise `reply_thai` and send it to the player.
- [x] 6.5 Add play buttons to the latest-turn panel for the AI reply, each suggestion and each correction's `corrected_thai` (PRD 4.9-47/48).
- [x] 6.6 Manual check: `fastthaig2p`/`thai_som` plays; `makham`/`newvoice_male` downloads (with and without `HF_TOKEN`) and plays; speed 0.7 is slower without a pitch drop.

### 7.0 Speech input (`speech.py`, Practice tab)

**Depends on:** 4.0 (Gemini audio path), 5.0 (`session.py`), 1.0 (keys).

**Specs:**
- `speech.py`:
  - `ASR_GEMINI = "Gemini audio"`, `ASR_TYPHOON = "Typhoon ASR"`
  - `allowed_asr_methods(provider, has_gemini_key, has_typhoon_key) -> (choices, default, mic_enabled, reason)`: provider Typhoon → only Typhoon ASR; provider Gemini → both, defaulting to Gemini audio; if the method's key is missing → microphone disabled, with the reason (PRD 4.6-33)
  - `transcribe_typhoon(audio_path, key, client_factory=...) -> str`: `client.audio.transcriptions.create(file=f, model=TYPHOON_ASR_MODEL).text`, with the same error mapping as `llm/typhoon.py`
- `session.send_audio(state, storage, audio_path, asr_method, provider, model, keys, llm=..., transcriber=...)`:
  - **Typhoon ASR:** transcribe → store the user message with `transcript` → same as `send_text`
  - **Gemini audio:** store the user message (no transcript yet) → `llm(..., audio_path=...)` → `update_message_transcript(id, result.user_transcript or "(no transcript)")`
  - the recording is not kept (PRD 4.6-35)
- UI:
  - `gr.Audio(sources=["microphone"], type="filepath", format="wav")` with a **Send recording** button
  - the `asr_method` dropdown, linked to `provider.change`
  - spoken turns are shown as `🎤 {transcript}`

- [x] 7.1 Write `speech.py`, with `tests/test_speech.py`: every provider × key combination in `allowed_asr_methods`; `transcribe_typhoon` call arguments with a fake client; error mapping.
- [x] 7.2 Write `session.send_audio` for both methods, with tests: the transcript is stored and shown on the user turn; corrections refer to the transcript.
- [x] 7.3 Add the microphone, Send recording and `asr_method` to `ui/practice.py`, with the enable/disable rules.
- [x] 7.4 Update `ui/render.py` to show the 🎤 prefix for spoken turns, with a test.
- [ ] 7.5 **Deferred** (the API side was checked with a TTS recording for all three combinations). Manual check (the microphone needs localhost or HTTPS; on Colab, use the share link): Gemini + Gemini audio, Gemini + Typhoon ASR, Typhoon + Typhoon ASR.

### 8.0 Vocabulary bank (`vocab.py`, `ui/vocabulary.py`)

**Depends on:** 2.0, 5.0 (keyword panel), 6.0 (audio).

**Specs:**
- `vocab.py`:
  - `keyword_to_vocab(keyword: Keyword, conv_type_name) -> dict`
  - `merge_into_existing(existing, new) -> dict`, which fills only the empty fields of the existing entry
  - `ensure_audio(entry, tts, settings, data_dir) -> entry`, which synthesises at speed 1.0 with the current model and voice and stores the path relative to the data dir
- Saving from the chat: `add_vocab` → if `created`, show "Saved ✓"; otherwise show `gr.Info("Already in vocabulary")` and an **Update existing** button that applies `merge_into_existing` (PRD 4.8-43).
- `ui/vocabulary.py`:
  - filters: a search box, a tag dropdown (`list_tags`) and a monastic-only checkbox
  - a read-only `gr.Dataframe` with the PRD 4.10-51 columns
  - `.select` on a row fills the edit form (every field) with **Save**, **Delete** (second step: a "Confirm delete" button) and **Play**
  - **Add new** clears the form
  - the table refreshes when the tab is opened and after every change
- Saving an entry added by hand, or one whose Thai changed, (re)generates its audio.

- [x] 8.1 Write `vocab.py`, with `tests/test_vocab.py` (field mapping, merge rule, relative audio paths with a fake TTS).
- [x] 8.2 Connect the keyword **Save** buttons in the latest-turn panel, with duplicate handling and feedback.
- [x] 8.3 Build the `ui/vocabulary.py` layout: filters, table, edit form.
- [x] 8.4 Write loading, filtering and refreshing.
- [x] 8.5 Write selecting a row → edit, Save, Add new, Delete with confirmation, and Play (synthesising if the file is missing).

### 9.0 Export (`export.py`, Vocabulary tab)

**Depends on:** 2.0, 6.0, 8.0.

**Specs:**
- `build_anki_model()`: `genanki.Model(ANKI_MODEL_ID, "Phra Farang Thai", fields=[Thai, Romanisation, English, PartOfSpeech, MonasticTerm, ExampleThai, ExampleEnglish, Tags, Audio], templates=[...], css=...)`. The two templates:
  - "Thai → English": front `{{Thai}}<br>{{Audio}}`; back `{{FrontSide}}<hr id=answer>{{Romanisation}}<br>{{English}}<br><i>{{ExampleThai}}</i><br>{{ExampleEnglish}}`
  - "English → Thai": front `{{English}}`; back `{{FrontSide}}<hr id=answer>{{Thai}}<br>{{Romanisation}}<br>{{Audio}}<br><i>{{ExampleThai}}</i>`
- `export_apkg(entries, data_dir, out_path, audio_resolver) -> (Path, warnings)`:
  - note GUID `genanki.guid_for(entry["thai"])`
  - Anki tags are the entry's tags with spaces replaced by `_`
  - the Audio field is `[sound:<basename>]`
  - `package.media_files` lists the absolute paths
  - a missing audio file goes through `audio_resolver`; if that fails, the entry is exported without audio and listed in the warnings
- `export_csv(entries, out_path) -> Path`: `utf-8-sig`, `csv.writer`, with a header row and no audio.
- File names: `exports/phra-farang-thai-{YYYYMMDD-HHMMSS}.apkg|.csv`.
- UI: a scope radio ("All entries" / "Current filter") (PRD 4.11-60), **Export .apkg**, **Export CSV**, and a `gr.File` download.

- [x] 9.1 Write `export.py` (`build_anki_model`, `export_apkg`, `export_csv`).
- [x] 9.2 Write `tests/test_export.py`:
  - the `.apkg` is a zip containing `collection.anki2` and the media files
  - the model has two templates
  - the GUID stays the same between exports
  - a missing audio file gives a warning
  - the CSV reads back with the same Thai text and the right header
- [x] 9.3 Add the export section to `ui/vocabulary.py`.
- [x] 9.4 Manual check in Anki desktop: import, check both cards and the audio; edit a word, export again and re-import, and check the note is updated, not duplicated.

### 10.0 History tab and custom conversation types (`ui/history.py`, `ui/conversation_types.py`)

**Depends on:** 2.0, 5.0 (`session.py`, `render.py`), 8.0 (saving keywords).

**Specs:**
- `session.load_conversation_state(storage, conversation_id) -> SessionState`: rebuilds the history, turns and last_turn from `content_json`/`user_text`/`transcript`, and loads the conversation's type, partner and level.
- `ui/history.py`:
  - a `gr.Dataframe` of conversations (title, type, partner, level, provider/model, updated)
  - selecting one shows a read-only `gr.Chatbot` (`render_chat`)
  - a turn selector showing that turn's keywords with Save buttons, reusing the 8.2 handler
  - **Rename** and **Delete** (with confirmation)
  - **Continue**: puts the state into the Practice `gr.State`, sets the type, partner and level dropdowns, and switches with `gr.Tabs(selected="practice")`
- `ui/conversation_types.py`:
  - a list of types, with built-ins marked 🔒
  - a form with name, description and scenario prompt (a large `gr.Textbox`)
  - **New**, **Save**, **Copy**, **Delete**
  - built-ins are read-only (Copy is allowed)
  - help text about the `{partner}`/`{level}`/`{user_role}` placeholders, and that the base rules, transliteration and output format are added automatically
  - after any change, refresh the Practice tab's type dropdown

- [x] 10.1 Write `load_conversation_state`, with a test (round trip through `start_conversation` + `send_text` + load).
- [x] 10.2 Build `ui/history.py`: the list, the view, Rename, Delete.
- [x] 10.3 Write Continue (state → Practice, tab switch).
- [x] 10.4 Add saving keywords from past turns in the History view.
- [x] 10.5 Build `ui/conversation_types.py`, with the dropdown refresh.
- [ ] 10.6 Manual check: create "Talking with a kuti builder about repairs" using `{partner}`, start a conversation with it, then reopen it from History and continue it.

### 11.0 End-to-end check and documentation

**Depends on:** everything above.

- [ ] 11.1 `python -m pytest` passes offline (disconnect from the network, or check that no test opens a socket).
- [ ] 11.2 Local end-to-end run through the PRD Success Metrics: text and spoken round trips for each provider and speech method; the register-correction check (send ครับ as a monk); a 20-word romanisation spot-check against `resources/transliteration.md`; a 20-turn Typhoon run measuring the JSON parse rate (target 95% or more).
- [ ] 11.3 Push to the public GitHub repo, fill in `profound-labs/phra-farang-thai-tutor` in `settings.GITHUB_REPO`, the notebook and the README badge. Open the notebook from the badge in a fresh Colab runtime: install, run with the secrets, allow Drive, have a conversation, save vocab, export. Check that no runtime restart was needed. Reset the runtime, run again, and check that vocab and history are still there.
- [ ] 11.4 If the Colab install upgrades core packages and forces a restart, relax the version ranges in `pyproject.toml` until it doesn't. Otherwise, document the restart in the notebook.
- [ ] 11.5 Write the open-question findings back into the PRD (speech-recognition accuracy, Typhoon JSON reliability and token budget, romanisation quality per provider), and adjust the defaults in `settings.py`.
- [x] 11.6 Finish `README.md`:
  - what the app is
  - local setup (`python -m venv`, `pip install -e .`, the env vars, `phra-farang-thai-tutor`)
  - Colab setup (the badge, the secrets with notebook access, Drive)
  - where data is stored
  - Anki import steps
  - development (`pip install -e ".[dev]"`, `python -m pytest`)
  - credits (PyThaiTTS, Typhoon, and Ajahn Jayasaro's transliteration with its source URL)
