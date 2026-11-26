# Phra Farang Thai Tutor

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/<owner>/<repo>/blob/main/notebooks/colab.ipynb)

Thai conversation practice for Western Buddhist monks ("Phra Farang"). Hold role-play
conversations in the monastic register with an AI partner (Google Gemini or Typhoon), hear
replies spoken with PyThaiTTS, and collect vocabulary for Anki.

Runs locally or in Google Colab.

## Local setup

```sh
python -m venv .venv
. .venv/bin/activate
pip install -e .
export GEMINI_API_KEY=...         # and/or OPENTYPHOON_API_KEY=...
phra-farang-thai-tutor            # or: python -m phra_farang_thai_tutor
```

Instead of exporting the keys, you can put them in a `.env` file in the folder you start the
app from (it is git-ignored). Variables already set in the environment take priority:

```sh
GEMINI_API_KEY=...
OPENTYPHOON_API_KEY=...
HF_TOKEN=...                      # optional
```

Then open http://127.0.0.1:7860. Start it from the project folder: `.env` is read from the
current folder, and data is stored in `data-local/` there (set `PHRA_FARANG_DATA_DIR` to change it).

## Google Colab

Click the badge above, add your API key(s) in the Colab **Secrets** panel with notebook access
turned on, and run both cells. Data is saved to Google Drive in `MyDrive/PhraFarangThaiTutor/`.

## Development

```sh
pip install -e ".[dev]"
python -m pytest
```
