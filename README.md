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
- Corrections, suggested replies and keywords come with every turn.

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

Your vocabulary and conversation history are saved in `MyDrive/PhraFarangThaiTutor/`, so they
are still there next time. If Drive access is declined, the app still runs, but the status
bar warns that nothing will be kept after the runtime is reset.

Next time, open the notebook again and run both cells. The secrets are remembered.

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

The app reads `.env` from the folder you start it in, and keeps its data there in
`pftt-data/` (the database, audio and exports). To keep the data elsewhere, set
`PHRA_FARANG_DATA_DIR` to a folder path, in the shell or in `.env`.

## 3. Using the app

1. In the **Practice** tab, choose the LLM provider, conversation type, partner and level.
   A provider marked "(no API key)" can't be used until you add its key and restart.
2. Click **New conversation**. The partner speaks first, and the reply is read aloud.
3. Answer by typing and clicking **Send**, or speak: click **Record**, speak Thai, then click
   **Send recording** (it stops the recording and sends it). Your browser asks for microphone
   permission the first time.
4. The panel on the right shows the latest reply's corrections, suggested replies and
   keywords. Click a suggested reply to copy it into the text box, and 🔊 to hear a phrase.
5. Click ▶ under any AI message (next to the copy icon) to hear it again.
6. Use **Show romanisation** and **Show English** to practise reading Thai script alone, and
   **☰ Settings** to hide or show the settings column.

**Speech recognition:** with Gemini you can choose *Gemini audio* (Gemini hears the recording
directly) or *Typhoon ASR*. With Typhoon, speech always goes through Typhoon ASR, so it needs
the Typhoon key.

**Voices:** the TTS model and voice can be changed in the settings column. The first time
you use a model, it is downloaded, which can take a minute. The *vachana* voices are saved
in a `voices/` folder in the folder you started the app from. *khanomtan* needs an extra,
multi-GB install: `pip install -e ".[khanomtan]"`.

**If something goes wrong:** errors appear in a red panel under the chat, with a copy button.
On the free tiers, a "rate limit" error means you've sent too many requests for now: wait a
minute, or switch to the other provider.

## Development

```sh
pip install -e ".[dev]"
python -m pytest
```

The tests run offline: they never call an API or download a TTS model.

## Credits

- [PyThaiTTS](https://github.com/PyThaiNLP/PyThaiTTS) for Thai text-to-speech.
- [Typhoon](https://docs.opentyphoon.ai/en/) by SCB 10X, and Google Gemini, for the
  conversation partner.
- The romanisation follows Ajahn Jayasaro's transliteration scheme:
  https://www.jayasaro.panyaprateep.org/transliteration
