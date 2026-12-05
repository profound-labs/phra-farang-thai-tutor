# Phra Farang Thai Tutor

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/profound-labs/phra-farang-thai-tutor/blob/main/notebooks/phra-farang-thai-tutor.ipynb)

Thai conversation practice for Western Buddhist monks ("Phra Farang").

You hold role-play conversations with an AI partner: a senior monk, a junior monk or a lay
supporter, in scenes such as pindapāta, paying respects to the abbot, or an invitation to a
house blessing. The partner speaks to you as a monk, and expects you to speak as one
(อาตมา, เจริญพร), and corrects lay-register words such as ครับ.

- Each reply is shown in Thai script, romanised Thai (Ajahn Jayasaro's scheme, with tone
  marks) and English, and is read aloud with a Thai voice.
- Type your answer in Thai, English or romanised Thai, or speak it into the microphone.
- Replies come with corrections of your Thai, suggested replies and keywords.
- Save keywords to a vocabulary bank and export it to Anki, with audio.
- Paste a list of Thai words or phrases and make Anki cards from it.
- Past conversations are kept, and you can write your own conversation scenarios.

The AI partner is **Google Gemini** or **Typhoon** (a Thai-specialised LLM). Both have a free
tier, and you need an API key for at least one of them.

You can run the app on your own computer, or in Google Colab with nothing to install.

## 1. Get an API key

You need at least one of these. Having both lets you switch provider when one hits its
free-tier limit.

| Key | Where to get it | Notes |
|---|---|---|
| `GEMINI_API_KEY` | https://aistudio.google.com/apikey | Sign in with a Google account, click **Create API key**. |
| `OPENTYPHOON_API_KEY` | https://playground.opentyphoon.ai/api-key | Sign up, then create a key. `TYPHOON_API_KEY` also works. |
| `HF_TOKEN` (optional) | https://huggingface.co/settings/tokens | A **Read** token. It makes the first download of a TTS voice faster and more reliable. |

Keep your keys private: don't paste them into the notebook or commit them to git.

## 2a. Run it in Google Colab

The easiest way to start. Your data is saved to your Google Drive.

1. Click the **Open in Colab** badge at the top of this page.
2. Click the **key icon** (🔑, **Secrets**) in the left sidebar. Add each key from step 1 with
   **Add new secret**: the name exactly as in the table (e.g. `GEMINI_API_KEY`), and the key
   as the value. Turn on **Notebook access** for each one.
3. Run the first cell (▶). It installs the app; this takes a minute or two.
4. Run the second cell. When asked, allow access to Google Drive.
5. The cell prints a public link like `https://xxxxxxxx.gradio.live`. Open it. Use this link,
   not the small preview in the notebook: the microphone only works over HTTPS.

The second cell keeps running while you use the app. To stop the app, stop the cell.

Your vocabulary and conversation history are saved on your Google Drive (see
[Where your data is stored](#4-where-your-data-is-stored)), so they are still there next time.
If Drive access is declined, the app still runs, but a warning at the top says that nothing
will be kept after the runtime is reset.

Next time, open the notebook again and run both cells. The secrets are remembered.

### How to Update the App

**To update the app** while the notebook is still connected:

- Open the **Runtime** menu in the menu bar at the top of the page and choose **Disconnect and delete runtime**
- Then run both cells again.

Stopping and re-running a cell is not enough: the running notebook keeps the version it started with.

![Disconnect Runtime](docs/disconnect-runtime.png)

Cell 1:

``` shell
!pip install -q "git+https://github.com/profound-labs/phra-farang-thai-tutor@main"
```

Cell 2:


``` python
from phra_farang_thai_tutor.app import main

main()
```

## 2b. Run it on your own computer

You need **Python 3.11 or newer** and **git**. Check with `python3 --version`.

Get the code and install it in a virtual environment:

```sh
git clone https://github.com/profound-labs/phra-farang-thai-tutor.git phra-farang-thai-tutor
cd phra-farang-thai-tutor
python3 -m venv .venv
. .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -e .
```

The first install downloads a few hundred MB of packages (the Thai TTS models and their
runtime).

Put your keys in a file named `.env` in the project folder:

```sh
GEMINI_API_KEY=your-gemini-key
OPENTYPHOON_API_KEY=your-typhoon-key
HF_TOKEN=your-hugging-face-token   # optional
```

Leave out any line you don't have a key for. Variables already set in your shell take
priority over `.env`. `.env` is git-ignored.

Start the app **from the project folder**:

```sh
. .venv/bin/activate              # if it isn't active already
phra-farang-thai-tutor            # or: python -m phra_farang_thai_tutor
```

Then open http://127.0.0.1:7860 in your browser. Stop the app with `Ctrl+C`.

The app reads `.env` from the folder you start it in, and keeps its data there too (see
[Where your data is stored](#4-where-your-data-is-stored)).

To update later, run `git pull` and then `pip install -e .` in the project folder.

## 3. Using the app

### Practice

1. In the **Practice** tab, choose the LLM provider, conversation type, partner and level.
   Typhoon is selected first if you have its key. A provider marked "(no API key)" can't be
   used until you add its key and restart.
2. Click **New conversation**. The partner speaks first, and the reply is read aloud.
   Changing the type, partner or level takes effect at the next new conversation.
3. Answer by typing and clicking **Send**, or speak: click **Record**, speak Thai, then click
   **Send recording** (it stops the recording and sends it). Your browser asks for microphone
   permission the first time.
4. The panel on the right shows the latest reply's corrections, suggested replies and
   keywords. Click a suggested reply to copy it into the text box, 🔊 to hear a phrase, and
   **Save** to add a keyword or a corrected phrase to your vocabulary. If it is already
   there, **Update existing** fills in the fields you had left empty. To add a word of your
   own, type it under the keywords (in Thai, English or romanised) and click **Add word**:
   the AI gives its Thai, romanisation, meaning and an example, and it can then be saved
   like the other keywords. In the conversation, corrections are shown under your message.
5. Click ▶ under any AI message (next to the copy icon) to hear it again. The
   **0.25× / 0.5× / 1×** buttons under the player set the playback speed for every phrase
   you play; the browser remembers it. The **Generate speed** slider above them sets the
   speed the voice is generated at; it is the same setting as the Speech speed slider.
6. Use **Show romanisation** and **Show English** to practise reading Thai script alone, and
   **☰ Settings** to hide or show the settings column. With the settings hidden, the
   conversation and the panel on the right share the width equally.

Your settings are remembered for the next time. **Reset to defaults**, at the bottom of the
settings column, sets them all back.

**Model:** leave it on *Default (recommended)* and the app uses the model it recommends for the
provider, which follows when the app is updated. Choose a model by name only to try a
different one.

**Status:** click **ⓘ Status** at the top to show or hide which API keys were found and where
the database is. Warnings (a missing key, Drive not mounted) are always shown.

**Speech recognition:** with Gemini you can choose *Typhoon ASR* (the default if you have a
Typhoon key) or *Gemini audio* (Gemini hears the recording directly). With Typhoon, speech
always goes through Typhoon ASR, so it needs the Typhoon key. Your recordings are not kept.

**Voices:** the TTS model, voice and speed can be changed in the settings column. The first
time you use a model, it is downloaded, which can take a minute. The *vachana* voices are
saved in a `voices/` folder in the folder you started the app from. *khanomtan* needs an
extra, multi-GB install: `pip install -e ".[khanomtan]"`.

### Vocabulary

The **Vocabulary** tab lists your saved words. Search in Thai, romanisation or English, or
filter by tag or monastic terms. Click a row to edit it, add tags (comma-separated), hear it
or delete it. **Add new** clears the form for a word of your own; click **Save** to keep it.
Click **⤓ Export** beside the filters to export the list (see [Export to Anki](#5-export-to-anki)).

### Generate

The **Generate** tab makes Anki cards from a list you paste: Thai words or phrases, one per
line. Under **Generate**, tick what each card should get:

- **Transliteration** and **Translation**, from the AI partner chosen in **☰ Settings**
  (this needs its API key).
- **Audio**, with the TTS model, voice and speed chosen on this tab.

Click **Generate**. The cards appear in a table, where you can correct any cell before
exporting; click a row to hear it. Then name the **Anki deck** and click **Export .apkg
(Anki)**. Untick everything but **Audio** to make audio cards for the Thai alone. The cards
are not added to your vocabulary.

You can also **upload a TSV file** (tab-separated text, UTF-8), such as a word list from a
spreadsheet or from Anki's *Notes in Plain Text* export, or paste its content under **…or
paste TSV content** and click **Load into the table**. Its rows go straight into the
table. A header row naming the columns (*Thai*, *Transliteration*, *Translation*, or
*Romanisation*, *English*, *Meaning*) says which column is which; other columns are
ignored. Without a header, the column written in Thai is the Thai and the others are
taken as Transliteration, then Translation. Then tick what to generate and click
**Generate**: only the empty cells are filled in, and only those words are sent to the AI.
Tick **Replace the transliterations and translations already in the table** to generate
them all again. Generate works on the table whenever the box of pasted words is empty
(loading a TSV empties it), so it also fills in a table you generated earlier.
**Export .tsv** saves the table (without audio) to upload again later.

In Anki, the cards have their own note type, *Phra Farang Thai (generated)*, with the fields
Thai, Transliteration, Translation and Audio. Each makes a Thai → Translation card, and a
Translation → Thai card if it has a translation. Importing the same Thai again updates its
card.

### History

The **History** tab lists past conversations. Click one to read it. You can hear its replies,
save keywords from any of them, rename or delete it, or click **Continue** to carry on with
it in the Practice tab.

### Conversation types

The **Conversation types** tab holds your own scenarios, such as talking with a builder about
repairs to your kuti. Click **New** (or **Copy** a built-in one, marked 🔒), describe the
scene, and click **Save**. You can write `{partner}`, `{level}` and `{user_role}` in the
text; the monastic register, transliteration and reply format are added automatically.

### If something goes wrong

Errors appear in a red panel under the chat, with a copy button. On the free tiers, a "rate
limit" error means you've sent too many requests for now: wait a minute, or switch to the
other provider.

## 4. Where your data is stored

| Where you run it | Data folder |
|---|---|
| Your computer | `pftt-data/` in the folder you start the app from |
| Colab, with Drive | `MyDrive/PhraFarangThaiTutor/` on your Google Drive |
| Colab, without Drive | `/content/PhraFarangThaiTutor/`, **lost when the runtime is reset** |

The folder holds the database (`phra_farang_thai_tutor.sqlite3`: vocabulary, conversations,
your conversation types and settings), `audio/` and `exports/`. Click **ⓘ Status** at the top
of the app to see the database path. To back up your data, stop the app and copy the folder.

On your own computer, you can keep the data elsewhere by setting `PHRA_FARANG_DATA_DIR` to a
folder path, in the shell or in `.env`.

## 5. Export to Anki

On the **Vocabulary** tab, click **⤓ Export** beside the filters to show the export options.
Choose **All entries** or **Current filter** (the search, tag and monastic filters), and the
**TTS model**, **Voice** and **Audio speed** for the audio in the export, then:

- **Export .apkg (Anki, with audio)**, then download the file. The audio is spoken with the
  chosen voice and speed first, so this can take a while the first time; it is kept, so
  exporting again is quick. The words' own audio in the app is not changed.
- **Export CSV**, for a spreadsheet. It has no audio.

A copy of each export stays in the `exports/` folder.

To import the `.apkg` into [Anki](https://apps.ankiweb.net/):

1. In Anki, choose **File → Import** and select the downloaded file.
2. The words appear in the deck **Phra Farang Thai**. Each makes two cards: Thai → English
   (with audio) and English → Thai.

You can export and import again as your vocabulary grows: existing notes are updated, not
duplicated. Words are matched by their Thai text, so if you change the Thai of a word, it is
imported as a new note and you can delete the old one in Anki. Make lasting edits in this app,
because a newer export can overwrite changes made in Anki. Deleting a word here does not
delete it from Anki.

## Development

```sh
pip install -e ".[dev]"
python -m pytest
```

The tests run offline: they never call an API or download a TTS model.

How the system prompt and the conversation history are sized for each provider is
explained in [docs/prompt-budget.md](docs/prompt-budget.md).

## Credits

- [PyThaiTTS](https://github.com/PyThaiNLP/PyThaiTTS) for Thai text-to-speech.
- [Typhoon](https://docs.opentyphoon.ai/en/) by SCB 10X, and Google Gemini, for the
  conversation partner.
- The romanisation follows Ajahn Jayasaro's transliteration scheme:
  https://www.jayasaro.panyaprateep.org/transliteration

## Licence

The code is released under the [MIT License](LICENSE). The libraries, TTS voices, API
services and the transliteration scheme credited above have their own terms.
