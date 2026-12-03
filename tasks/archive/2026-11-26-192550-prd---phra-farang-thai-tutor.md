# PRD: Phra Farang Thai Tutor

## 1. Introduction / Overview

**Phra Farang Thai Tutor** is a Python app for Western Buddhist monks ("Phra Farang") who are learning Thai. The user practises spoken and written Thai by holding role-play conversations with an AI partner, and builds up a personal vocabulary bank that can be exported to Anki.

Monks need Thai that most courses don't teach. They need the monastic register: อาตมา for "I", เจริญพร instead of ครับ, and the words lay people use to a monk, such as นิมนต์, ถวาย and หลวงพ่อ. They also need the situations of monastic life: alms round, paying respects to a senior monk, being invited by lay supporters. Generic tutors teach lay speech, which is wrong for a monk to use.

The app:

- runs an LLM as the conversation partner, using prompts written for monastic life. The user can choose between two providers: **Google Gemini** (free tier) and **Typhoon** (a Thai-specialised LLM from SCB 10X, https://docs.opentyphoon.ai/en/, free to use);
- speaks Thai aloud with PyThaiTTS and accepts spoken Thai from the microphone;
- shows each AI turn in Thai script, romanised Thai (Ajahn Jayasaro's scheme with Unicode tone marks) and English;
- corrects the user's Thai and suggests replies;
- saves vocabulary with its context, keeps conversation history in SQLite, and exports to Anki (`.apkg` with audio, plus CSV).

**Goal:** An installable Python package, with proper modules and tests, published in a public GitHub repo. It runs locally, and in Google Colab from a two-cell launcher notebook that installs the package from GitHub. It gives a monk a realistic, register-correct Thai conversation practice partner, and collects useful vocabulary along the way.

## 2. Goals

1. The same package runs locally (`pip install -e .`, then `phra-farang-thai-tutor`) and in Google Colab (open the launcher notebook, run it) with no code edits.
2. The user can hold a full spoken conversation: speak Thai into the microphone, hear the AI reply in Thai, and see the text with romanisation and translation.
3. The AI addresses the user, and expects to be addressed, in the correct monastic register for the chosen conversation partner.
4. The user can save a keyword from any AI turn to the vocabulary bank in one click.
5. The vocabulary bank exports to an Anki `.apkg` file with audio. It imports into Anki without errors and the audio plays.
6. Vocabulary, custom conversation types and conversation history survive a restart. On Colab they survive the runtime being reset, because they are stored on Google Drive.
7. Only free LLM usage is needed: free-tier Gemini models, or the free Typhoon API.
8. The user can switch between the Gemini and Typhoon providers from the UI. Every feature works with either one: structured replies, corrections, keywords and speech input.

## 3. User Stories

- **US-1** As a newly arrived Western monk, I want to practise the exchange at alms round (pindapāta) at Beginner level, so I can respond properly when lay people offer food.
- **US-2** As a monk, I want the AI to play a senior monk (e.g. the abbot), so I learn how to address and pay respects to an elder in Thai.
- **US-3** As a monk, I want to *speak* my reply in Thai and have the app understand it, so I practise pronunciation and listening, not just typing.
- **US-4** As a learner, I want each AI reply read aloud, with a speed control, so I can follow it while my listening is still weak.
- **US-5** As a learner, I want to hide the romanisation and English, so I can practise reading Thai script, and reveal them when I'm stuck.
- **US-6** As a learner, I want my mistakes corrected, including the wrong register (e.g. ครับ where a monk says เจริญพร), so I don't build bad habits.
- **US-7** As a learner, I want suggested replies, each with romanisation and English, so I can keep the conversation going when I don't know what to say.
- **US-8** As a learner, I want to save keywords from a reply to my vocabulary bank with one click, with the sentence they came from.
- **US-9** As a learner, I want to edit, tag and delete my vocabulary entries, so the bank stays tidy.
- **US-10** As a learner, I want to export my vocabulary to Anki with audio, so Anki can handle spaced repetition.
- **US-11** As a teacher or advanced learner, I want to write my own conversation type with its own system prompt, e.g. "Talking with a kuti builder about repairs".
- **US-12** As a Colab user, I want my data saved to Google Drive, so it is still there next time I open the notebook.
- **US-13** As a user, I want to reopen a past conversation and review it.
- **US-14** As a user, I want to choose among several Thai voices (e.g. a male voice), so the speaker sounds right for the role.
- **US-15** As a user, I want to switch to Typhoon, a Thai-specialised LLM, so I can compare how natural its Thai is, and keep practising when I hit the Gemini free-tier quota.

## 4. Functional Requirements

### 4.0 Packaging and distribution

P1. The app must be a standard Python package, `phra_farang_thai_tutor`, in a `src/` layout, with a `pyproject.toml` (build backend: hatchling) and `requires-python = ">=3.11"` (Colab currently runs 3.12). The package must declare its dependencies.
P2. Code must be split into modules by concern: settings, config/environment, storage, prompts, models, LLM providers, TTS, speech, vocabulary, export, and UI (one module per tab).
P3. Prompt texts and the built-in conversation types must be data files inside the package (Markdown/TOML under `phra_farang_thai_tutor/data/`). They are loaded with `importlib.resources`, so they are installed with the package and can be edited without touching code.
P4. Launching:
- **Locally:** a console script `phra-farang-thai-tutor` and `python -m phra_farang_thai_tutor` must both start the app.
- **On Colab:** a launcher notebook `notebooks/phra-farang-thai-tutor.ipynb` must do the following in two cells:
  1. `!pip install -q git+https://github.com/profound-labs/phra-farang-thai-tutor@main`
  2. `from phra_farang_thai_tutor.app import main; main()`

The README must have an "Open in Colab" badge linking to the notebook.
P5. On Colab, the app must run **inside the notebook kernel** (imported and called), not as a `!python …` subprocess. Colab secrets (`userdata.get`) and the Drive mount only work in the kernel.
P6. The repo must have a pytest test suite under `tests/` that runs without network access, API keys or TTS model downloads.

### 4.1 Environment and configuration

1. (Replaced by §4.0.)
2. The app must detect whether it is running in Google Colab, by checking whether `google.colab` can be imported.
3. The app must read `GEMINI_API_KEY`:
   - locally, from the environment variable `GEMINI_API_KEY`;
   - on Colab, from `google.colab.userdata.get("GEMINI_API_KEY")`, falling back to the environment variable.
3a. The app must read `OPENTYPHOON_API_KEY` (the name the Typhoon docs use) the same way: env var locally, Colab secrets on Colab. It may also accept `TYPHOON_API_KEY` as an alias. Keys are created at https://playground.opentyphoon.ai/api-key.
4. The app must read an optional `HF_TOKEN` the same way: env var locally, Colab secrets on Colab. If found, it must be set in `os.environ["HF_TOKEN"]` before any model is downloaded, so Hugging Face Hub requests are authenticated. If it is missing, the app must still work.
5. The app needs only one of the two LLM keys. If neither key is found, the app must still launch, and the UI must explain how to set a key, locally and on Colab. A provider with no key must be shown as unavailable (e.g. greyed out, or marked "(no API key)") in the provider dropdown. The default provider is the first one that has a key, with Typhoon first.
6. Dependencies are installed by `pip` from `pyproject.toml`, both locally and in the Colab launcher notebook. The app does not install packages itself.
7. On Colab the Gradio app must launch with a public share link (`share=True`), or inline if that works with the microphone. Locally it must launch on `127.0.0.1`. The port and share flag should be constants in `settings.py`.
8. All user-tunable settings must be constants in one settings module (`settings.py`): the model list for each provider, default TTS model and voice, data directory, Drive folder name, and default level.

### 4.2 Data storage and Google Drive

9. All persistent data must live in one SQLite file, `phra_farang_thai_tutor.sqlite3`.
10. On Colab, the app must mount Google Drive (`google.colab.drive.mount("/content/drive")`) and store the database in `/content/drive/MyDrive/PhraFarangThaiTutor/`, creating the folder if needed. If mounting fails or is declined, it must fall back to `/content/` and show a warning in the UI that the data won't persist.
11. Locally, the database must be stored in a configurable folder, by default `pftt-data/` in the folder the app is started from (the project folder, where `.env` is also read). The UI must show the database path.
12. Generated audio files (TTS output, kept vocabulary audio) must be stored in an `audio/` subfolder next to the database, so they also persist on Drive.
13. Exported files (`.apkg`, `.csv`) must be written to an `exports/` subfolder next to the database, and offered as downloads in the UI.
14. The database schema must include at least these tables:
    - `vocabulary`: id, thai, romanisation, english, part_of_speech, is_monastic_term (bool), example_thai, example_english, conversation_type, tags, audio_path, created_at, updated_at
    - `conversation_types`: id, name, description, system_prompt, is_builtin (bool), created_at
    - `conversations`: id, title, conversation_type_id, partner_role, level, provider, model, created_at, updated_at
    - `messages`: id, conversation_id, role (user/assistant), content_json (the full structured AI response or user input), user_text, transcript (for spoken input), created_at
    - `preferences`: key, value_json, updated_at. The Practice tab's selections (provider, model, speech recognition, conversation type, partner, level, TTS model, voice, speed, autoplay, show romanisation, show English), restored when the app starts or the page is reloaded. A saved value that is no longer valid (e.g. a provider without a key) falls back to its default.
15. The app must create the tables on first run, and must not lose data on later runs. A simple schema version number must be stored, so a later version can migrate the data.

### 4.3 Conversation setup

16. The UI must have an **LLM provider** dropdown (*Gemini*, *Typhoon*) and a **model** dropdown whose options depend on the provider. Both model lists are hard-coded constants in `settings.py`, and the first entry in each list is the default:
    - Gemini: free-tier models, e.g. `gemini-2.5-flash`, `gemini-2.5-flash-lite`
    - Typhoon: `typhoon-v2.5-30b-a3b-instruct` (128K context). `typhoon-v2.1-12b-instruct` (56K context) was in the list until it was retired (the API answers "Model not found", checked 2026-12-03).

    The user can switch provider in the middle of a conversation. The next turn is sent to the new provider with the same history. Each message records which provider and model produced it.
17. The UI must have a **conversation type** dropdown with these built-in types:
    - Pindapāta (alms round), receiving food
    - Greeting and paying respects to a senior monk
    - A lay supporter inviting a monk (dāna, chanting, a house blessing)
    - Daily monastery chores and work periods
    - Free conversation
18. The UI must have a **conversation partner** dropdown: *Senior monk*, *Junior monk*, *Lay supporter*.
19. The UI must have a **level** dropdown: *Beginner*, *Intermediate*, *Advanced*.
20. The selected conversation type, partner and level must be templated into the system prompt sent to Gemini.
21. The user must be able to create, edit and delete **custom conversation types**: a name, a short description and a system prompt. Custom types appear in the dropdown alongside the built-in ones. Built-in types cannot be deleted, but a user can copy one to make a custom type.
22. Custom system prompts must support the placeholders `{partner}`, `{level}` and `{user_role}`, filled in the same way as for built-in types. The common rules (monastic register, output format, transliteration) must always be added to a custom prompt, so the user's prompt only describes the scenario.
23. The user must be able to start a **new conversation**, which saves the current one and clears the chat.

### 4.4 Prompting and the monastic register

24. The base system prompt must tell Gemini that:
    - the user is a Western Buddhist monk (bhikkhu) learning Thai;
    - the AI plays the selected partner and stays in role;
    - the AI must use the correct register for that partner speaking to a monk:
      - a lay supporter uses ครับ/ค่ะ, นิมนต์, ถวาย, พระคุณเจ้า/หลวงพ่อ/ท่าน etc.;
      - a senior monk speaks as a senior monk to a junior one;
      - a junior monk speaks respectfully to the user as a senior;
    - the AI must expect the user to speak as a monk (อาตมา/ผม, เจริญพร, etc.) and treat lay-register words used by the user as mistakes to correct;
    - the content must suit a monk: nothing that encourages the monk to break the Vinaya (e.g. suggesting the monk handle money, eat after midday, or ask for food unprompted). The scenarios should reflect real Thai monastery life, in the Thai Forest tradition by default.
25. Level must control the difficulty:
    - **Beginner:** short sentences, common words, one idea per turn, a slow pace, and always suggested replies.
    - **Intermediate:** natural everyday sentences, some idioms, and suggested replies.
    - **Advanced:** natural speed and vocabulary, including Dhamma and monastic terms. Suggested replies only when the user seems stuck.
26. The AI must start the conversation itself (e.g. the lay supporter greets the monk) as soon as a new conversation is started, so the user doesn't face a blank screen.

### 4.5 Structured AI response

27. Each LLM request must ask for a **JSON response** with a defined schema, which is the same for both providers:
    - **Gemini:** use the API's structured output (`response_mime_type="application/json"` with `response_schema`).
    - **Typhoon:** the API has no documented JSON mode (`response_format`). Instead, the system prompt must describe the schema and include an example JSON reply, and the app must parse the reply leniently: strip Markdown code fences, take the outermost `{…}`, then validate. Asking for the reply through OpenAI-style tool calling, which Typhoon supports, is an acceptable alternative if it proves more reliable (see Open Questions).

    The schema is:
    - `reply_thai`: the partner's reply in Thai script
    - `reply_romanisation`: the reply in the transliteration scheme (§4.7)
    - `reply_english`: the English translation
    - `corrections`: a list of `{ original, corrected_thai, corrected_romanisation, explanation_english }` for the user's last message. Empty if the message was correct. Register mistakes count.
    - `suggested_replies`: a list of 1–3 `{ thai, romanisation, english }`
    - `keywords`: a list of 2–6 `{ thai, romanisation, english, part_of_speech, is_monastic_term, example_thai, example_english }`. By default the example is the sentence the word appeared in.
    - `user_transcript`: when the user spoke and the audio was sent straight to Gemini, what Gemini heard (see §4.6). Otherwise empty.
28. If the response is not valid JSON or doesn't match the schema, the app must retry once and then show the raw text with an error note, without crashing.
29. The full conversation history must be sent with each request, so the conversation stays coherent.
30. API errors must be shown in the UI as a readable message, and the user's input must not be lost. This includes quota or rate-limit errors (HTTP 429), which are common on the free tier, and invalid keys. On a 429 error the message should suggest switching to the other provider, if it has a key.
30a. All LLM calls must go through a small provider layer, e.g. a `generate_turn(provider, model, system_prompt, history, user_input) -> TurnResult` function, with one implementation per provider. The rest of the app must not depend on which provider is in use.

### 4.6 User input: text and speech

31. The user must be able to type in Thai, English or romanised Thai, or a mix. The AI must understand all of these. If the user writes in English or romanisation, the corrections must show how to say it in Thai.
32. The user must be able to **record speech** from the microphone (a Gradio `Audio` component with `sources=["microphone"]`) and send it.
33. Spoken input must be transcribed to Thai text. There are two speech-recognition methods, chosen with a **Speech recognition** dropdown:
    - **Gemini audio:** send the audio to the Gemini chat model in the same request. Gemini returns `user_transcript` together with its reply, so only one request is made.
    - **Typhoon ASR:** first transcribe the audio with Typhoon's ASR API (model `typhoon-asr-realtime`, OpenAI-compatible: `client.audio.transcriptions.create(file=…, model="typhoon-asr-realtime")`, accepts WAV, MP3, FLAC, OGG and Opus). Then send the transcript to the chat model as ordinary text.

    Typhoon's chat models do not accept audio, so when the provider is Typhoon, speech must go through Typhoon ASR. When the provider is Gemini, the user can choose either method; the default is Typhoon ASR, or Gemini audio if only the Gemini key is set. If the chosen method's key is missing, the microphone must be disabled and the UI must say why.
34. The transcript must be shown in the chat as the user's message, marked as spoken (e.g. 🎤). Corrections must refer to the transcript.
35. Recorded user audio does not need to be kept after the transcript is received, unless that is easy (out of scope, §5).

### 4.7 Transliteration

36. All romanised Thai must follow **Ajahn Jayasaro's transliteration scheme**, as described in `resources/transliteration.md` (source: https://www.jayasaro.panyaprateep.org/transliteration).
37. Because the scheme has no tone marks, the app must add **tones as Unicode combining diacritics** on the main vowel of each syllable:
    - mid: no mark (e.g. `kin`)
    - low: grave (e.g. `kài`)
    - falling: circumflex (e.g. `mâi`)
    - high: acute (e.g. `máa` → in this scheme `mā́`)
    - rising: caron (e.g. `khǎo`)

    On long vowels the macron comes first, then the tone mark (e.g. `ā́`, `ā̌`). The app must normalise the text to Unicode NFC where possible.
38. The key rules of the scheme must be kept as a condensed prompt file in the package (`data/prompts/transliteration_rules.md`), not the full 262-line resource, to keep the prompt token count reasonable. This means the consonant and vowel table, the tone-mark convention and a few worked examples from the word list. The section is added to every system prompt.
39. The LLM (Gemini or Typhoon) produces the romanisation. The app does not compute romanisation itself (see §5 and Open Questions).

### 4.8 Chat display

40. Each AI turn must show:
    - Thai script (large, readable font)
    - romanisation
    - English translation
    - corrections of the user's last message, if any, visually distinct (e.g. a highlighted box)
    - suggested replies, each with Thai, romanisation, English and a play button
    - keyword chips, each with Thai, romanisation, English and a **Save to vocabulary** button
41. There must be two toggles, **Show romanisation** and **Show English**. They apply to all turns, so the user can practise reading Thai script alone.
42. Clicking a suggested reply must copy its Thai text into the input box, so the user can send it or edit it.
43. Saving a keyword must give visible feedback ("Saved ✓"). If the same Thai word is already in the bank, the app must say so and not create a duplicate, or offer to update the existing entry.

### 4.9 Text-to-speech

44. TTS must use **PyThaiTTS** (`from pythaitts import TTS`). The default model is `makham` with voice `newvoice_male`.
45. The UI must have a **TTS model** dropdown and a **voice** dropdown. The voice list depends on the selected model. It is hard-coded from the PyThaiTTS README:
    - `fastthaig2p`: `thai_som`
    - `makham`: `newvoice_female`, `newvoice_male` (default)
    - `makham_paradee`: a single voice
    - `vachana`: `th_f_1`, `th_m_1`, `th_f_2`, `th_m_2`
    - `khanomtan`: `Linda`
    - `lunarlist_onnx`: a single voice
46. A model must be downloaded and loaded only when it is first selected or used, and kept in memory after that. The UI must show a "Downloading / loading model…" status, and errors (e.g. download failures) must appear in the UI.
47. Each AI turn must have a **play** button. **Autoplay** of new AI turns must be on by default and switchable off.
48. Play buttons must also be shown for each suggested reply, each correction (the corrected Thai) and each vocabulary entry.
49. There must be a **speech speed** control (e.g. 0.5×–1.5×, default 1.0×). PyThaiTTS has no speed parameter, so the speed must be applied either by time-stretching the audio without changing pitch (e.g. `librosa.effects.time_stretch`) or by setting the browser playback rate. The developer chooses whichever works in Gradio on both Colab and locally.
50. Generated audio must be cached by (model, voice, text), so playing the same phrase again doesn't re-synthesise it.

### 4.10 Vocabulary bank

51. A **Vocabulary** tab must list all entries in a table with these columns: Thai, romanisation, English, part of speech, monastic term, example (Thai + English), conversation type, tags, date added.
52. The user must be able to **search and filter** by text (Thai or English), tag and monastic-term flag.
53. The user must be able to **add** an entry by hand, and to **edit** or **delete** any entry. Deleting must ask for confirmation.
54. Each entry must have a play button. When an entry is saved, its audio is generated with the current TTS model and voice and stored in `audio/`, so the export can include it.
55. The user must be able to add free-text **tags** to an entry (comma-separated).

### 4.11 Anki export

56. The app must export the vocabulary bank as an **Anki `.apkg` package** that includes audio, built with the `genanki` library.
57. The export must use one custom note type, "Phra Farang Thai", with fields: Thai, Romanisation, English, PartOfSpeech, MonasticTerm, ExampleThai, ExampleEnglish, Tags, Audio (`[sound:…]`), ExampleAudio (optional, see Open Questions).
58. Each note must produce **two cards**:
    - Thai → English (front: Thai and audio; back: romanisation, English, example)
    - English → Thai (front: English; back: Thai, romanisation, audio, example)
59. The note type and deck must have **fixed IDs** (constants in `settings.py`), so re-importing updates existing notes instead of creating duplicates. Each note's GUID must come from the entry's Thai text, or from its database id.
60. The user must be able to export **all** entries or only the **filtered** entries (e.g. by tag).
61. The app must also offer a plain **CSV export** (UTF-8, header row, one row per entry), as the original request asked. The CSV does not include audio.
62. Export files must be offered as Gradio file downloads. On Colab they are also stored on Drive in `exports/`.

### 4.12 Conversation history

63. Every conversation and its messages must be saved to SQLite as the conversation goes on, not only at the end.
64. A **History** tab (or sidebar) must list past conversations: title, type, partner, level, date. The title is generated from the type and date, and can be edited.
65. The user must be able to **open** a past conversation to read it (with play buttons and save-to-vocabulary still working), **continue** it, or **delete** it (with confirmation).

## 5. Non-Goals (Out of Scope)

- Multiple user accounts or profiles. One user per database file.
- An offline or local LLM. Only the Gemini and Typhoon APIs, for now. No other providers, though the provider layer (requirement 30a) should make adding one easy.
- Self-hosted Typhoon ASR (`pip install typhoon-asr`). Only the hosted API is in scope.
- Paid Typhoon tiers, e.g. "Typhoon API Pro" on Together.ai.
- Pāli chanting practice.
- Spaced repetition inside the app. Anki does this.
- Computing Thai romanisation in code (e.g. with PyThaiNLP's romanisation). The LLM produces it, guided by the condensed scheme in the prompt.
- Scoring pronunciation beyond what the transcript and corrections show.
- Keeping the user's own voice recordings.
- Paid Gemini features, or models that require billing.
- Publishing to PyPI, a desktop app or a mobile app. The package is installed from GitHub.
- A single-file version for pasting into Colab.
- Support for a private repo (a GitHub token in Colab). The repo is public.

## 6. Design Considerations

- **Layout (Gradio `Blocks`)**, with three tabs:
  1. **Practice**: a settings panel (LLM provider, model, speech recognition, conversation type, partner, level, TTS model, voice, speed, autoplay, show-romanisation, show-English), a chat area, and an input row (text box, microphone, send, new conversation).
  2. **Vocabulary**: search and filter, a table, an add/edit form, and export buttons (`.apkg`, `.csv`).
  3. **History**: a list of past conversations with open, continue and delete.

  A **Settings / Custom conversation types** section can be a fourth tab or an accordion.
- Thai text should use a font that renders Thai well, at a larger size than the English, e.g. via CSS with `"Sarabun", "Noto Sans Thai", sans-serif` from Google Fonts.
- Corrections should be visually distinct (a soft-coloured box), and register corrections should be labelled ("Register").
- Keyword chips and suggested replies should be compact and clickable. Gradio's `gr.Chatbot` may not support buttons inside messages. If not, the latest AI turn's keywords and suggestions should be shown in a panel below the chat, built from Gradio components, and earlier turns' keywords can be saved from the History view.
- The status of the API key, Drive mount and DB path, and the TTS model loading state, should be visible in a small status bar.

## 7. Technical Considerations

- **Typhoon API** (from https://docs.opentyphoon.ai/en/):
  - It is OpenAI-compatible: use the `openai` package with `base_url="https://api.opentyphoon.ai/v1"` and `api_key=<OPENTYPHOON_API_KEY>`. Calls are `client.chat.completions.create(...)` and `client.audio.transcriptions.create(...)`.
  - Rate limits for each chat model: 5 requests/s, 200 requests/min. ASR: 100 requests/min. A rate-limit error is HTTP 429 with `"code": "rate_limit_exceeded"`.
  - `max_tokens` defaults to **150**, which is too short for the JSON reply. Set it explicitly, e.g. 2048. The docs say the limit of 8192 tokens is shared with the prompt, but in practice the API accepts much longer prompts (see Open Question 1b). Long conversations still send only the most recent turns to Typhoon.
  - Recommended sampling settings: `temperature` 0.6, `top_p` 0.95, `repetition_penalty` 1.05. `repetition_penalty` is not a standard OpenAI parameter, so pass it via `extra_body`.
  - Typhoon has no JSON mode and no list-models endpoint, so both model lists stay hard-coded.
  - The API is described as a free "research showcase" in beta. Expect occasional downtime, and treat Gemini as the fallback.
- **Python packages:** `gradio`, `google-genai` (the current Gemini SDK, `from google import genai`), `openai` (for Typhoon), `pythaitts`, `genanki`, `numpy`, `soundfile` (WAV writing), and possibly `librosa` (time-stretching). `sqlite3` is in the standard library.
- **PyThaiTTS API** (from its README):
  - `tts = TTS(pretrained="fastthaig2p")`
  - `tts.tts(text, speaker_idx="thai_som", filename="out.wav")` returns the file path; `return_type="waveform"` returns a NumPy array.

  Sample rates differ by model: 24000 Hz for fastthaig2p and makham, 22050 for vachana and lunarlist_onnx, 16000 for khanomtan. These are kept as a per-model constant. Verify the voice names and the HF Hub behaviour when implementing.
- **HF_TOKEN** must be exported before PyThaiTTS (or `huggingface_hub`) is imported or downloads a model.
- **Gemini:** use `response_mime_type="application/json"` with a `response_schema`. Spoken input is sent as an inline audio part (WAV/WebM bytes from Gradio) in the same request as the conversation history. Watch the free-tier rate limits, and keep requests to one per turn.
- **Colab specifics:**
  - `google.colab.userdata.get()` raises an error if the secret doesn't exist or notebook access isn't granted; catch it.
  - The Drive mount asks for authorisation interactively.
  - Gradio's microphone needs HTTPS. The share link provides this; inline Colab output may not.
- **Package layout:** `src/phra_farang_thai_tutor/` with `settings.py`, `config.py`, `storage.py`, `prompts.py`, `models.py`, `llm/` (`base.py`, `parsing.py`, `gemini.py`, `typhoon.py`), `tts.py`, `speech.py`, `vocab.py`, `export.py`, `ui/` (one module per tab, plus `render.py` and `styles.css`), `app.py` and `__main__.py`. Data files live in `data/`. Hatchling includes every file under the package directory in the wheel by default.
- **Installing on Colab:** Colab comes with many packages already installed (numpy, pydantic, gradio may be present). Use version ranges in `pyproject.toml` that accept Colab's versions, so pip doesn't upgrade core packages. Upgrading packages that are already imported forces a "Restart runtime". If a restart turns out to be unavoidable, the notebook must say so in a comment.
- **Pinning:** the notebook installs `@main` by default. A tag (e.g. `@v0.1.0`) can be used for a stable version.
- **SQLite on Google Drive:** Drive's FUSE mount can be slow, and does not handle concurrent writers well. Use a single connection with short transactions and commit after each write. Keep audio files as files, not as BLOBs.
- **Thread safety:** Gradio runs handlers in threads, so create SQLite connections per call, or use `check_same_thread=False` with a lock. The TTS model cache also needs a lock.

## 8. Success Metrics

- The package installs and runs locally (Linux), and in a fresh Colab runtime from the launcher notebook, with only the secrets set up and no runtime restart.
- `python -m pytest` passes offline.
- A full spoken round trip works on both platforms, and with both providers: record Thai → see transcript → see and hear the reply. This covers Gemini with Gemini audio, Gemini with Typhoon ASR, and Typhoon with Typhoon ASR. It takes under about 10 seconds after the TTS model is loaded.
- With Typhoon, at least 95% of replies over a 20-turn test conversation parse into the JSON schema without falling back to raw text.
- In manual tests of each built-in conversation type and partner, the AI uses the correct monastic register. When the user (as a monk) uses ครับ instead of เจริญพร, or ผม/ฉัน where อาตมา fits, the AI corrects it.
- The romanisation in replies follows the Jayasaro scheme with Unicode tone marks, checked by spot-checking 20 words against `resources/transliteration.md`.
- The exported `.apkg` imports into Anki desktop without errors and produces two cards per word with working audio. Re-importing after edits updates the notes instead of duplicating them.
- The CSV export opens correctly (UTF-8 Thai) in a spreadsheet and imports into Anki.
- Vocabulary, custom types and history are still there after restarting the app locally, and after a Colab runtime reset (Drive).

## 9. Open Questions

1. **Speech recognition:** which is more accurate for a foreign learner's accented Thai, Gemini audio or Typhoon ASR? The answer should set the default for the Gemini provider.
    - *Status:* not yet compared with a learner's speech. Typhoon ASR is the default for now.
1a. **Typhoon structured output:** is a JSON-only prompt with lenient parsing reliable enough, or should Typhoon use tool calling to return the reply? Decide after testing both on `typhoon-v2.5-30b-a3b-instruct`.
    - *Status:* the JSON-only prompt with lenient parsing is implemented. The parse rate over a 20-turn run has not been measured.
1b. **Typhoon token budget:** does the 8192-token limit really include the prompt for the 128K-context model? If it does, how many history turns should be kept, and should the transliteration section be shortened for Typhoon?
    - *Status:* answered (2026-12-03). The docs contradict each other: the models page gives 128K, while the tokens page and API reference give 8K shared by prompt and reply. Measured on the API, the 8K limit is not enforced for `typhoon-v2.5-30b-a3b-instruct`: a 31,183-token prompt was answered in 4.6 s, and `max_tokens=12000` was accepted. The built-in types' system prompts are 4,280–4,460 tokens (13,300–13,900 characters, about 3.1 characters per token); the transliteration section alone is 1,305 tokens and is kept, since the romanisation depends on it. The old 14,000-character budget left history at its 2,000-character minimum, so Typhoon forgot the conversation after a few turns. History now has its own budget, apart from the system prompt: up to `TYPHOON_HISTORY_BUDGET_CHARS = 24000` (about 8K tokens) and `TYPHOON_HISTORY_MAX_MESSAGES = 40`. The cap follows Typhoon's prompting guide, which says the model does best with short contexts.
1c. **Romanisation quality:** Typhoon is stronger in Thai, but it may follow the Jayasaro scheme and its tone marks less reliably than Gemini. Should one provider be preferred for romanisation?
    - *Status:* not yet spot-checked.
2. **Tone-mark details:** should the tone mark go on the first vowel letter of a diphthong (e.g. `kháo` vs `khaó`)? Are any example words with the final tone marks wanted in `transliteration_rules.md`?
3. **Example-sentence audio:** should each Anki note also include audio of the example sentence? That doubles the TTS work at export time.
4. **Default Thai voice per partner:** should the partner choose the voice automatically, e.g. a male voice for monks and a selectable one for lay supporters, or should it stay a manual setting?
5. **Monastic tradition:** should the prompts assume the Thai Forest tradition (Dhammayut/Mahānikāya forest monasteries)? Should this be a setting?
6. **Gemini model list:** which exact model IDs should be in the default list? Free-tier availability changes over time.
7. **Export scope:** for repeated exports, should there be an "only entries added since the last export" option?
