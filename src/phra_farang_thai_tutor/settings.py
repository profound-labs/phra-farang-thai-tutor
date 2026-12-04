"""User-tunable constants. Edit these to change models, voices, paths and server settings."""

# --- LLM providers -----------------------------------------------------------

PROVIDER_GEMINI = "gemini"
PROVIDER_TYPHOON = "typhoon"

# Display labels for the provider dropdown, in order of preference for the default.
PROVIDER_LABELS = {
    PROVIDER_TYPHOON: "Typhoon",
    PROVIDER_GEMINI: "Gemini",
}

# The first entry in each list is the default model. Free-tier availability changes over time.
GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
]

# typhoon-v2.1-12b-instruct was retired: the API answers "Model not found" (checked
# 2026-12-03).
TYPHOON_MODELS = [
    "typhoon-v2.5-30b-a3b-instruct",  # 128K context
]

MODELS_BY_PROVIDER = {
    PROVIDER_GEMINI: GEMINI_MODELS,
    PROVIDER_TYPHOON: TYPHOON_MODELS,
}

# The model setting that names no model: the app uses the provider's recommended model,
# the first in its list above, so the choice follows when the list is updated.
MODEL_DEFAULT = "default"
MODEL_DEFAULT_LABEL = "Default (recommended)"

# Recent google-genai versions default to the `v1` API, which rejects system instructions
# ("Developer instruction is not enabled for api version v1"). Structured output and
# system instructions need `v1beta`.
GEMINI_API_VERSION = "v1beta"

TYPHOON_BASE_URL = "https://api.opentyphoon.ai/v1"
TYPHOON_ASR_MODEL = "typhoon-asr-realtime"

# The API default is 150 tokens, far too short for the JSON reply.
TYPHOON_MAX_TOKENS = 2048
# The history sent with each request: the most recent messages, up to both limits. It is
# budgeted apart from the system prompt (about 13,800 characters, 4,400 tokens).
# Some Typhoon docs give an 8K-token limit shared by prompt and reply, but the API accepts
# prompts of over 31K tokens (checked 2026-12-03), and the model has a 128K context. The
# limits are here because Typhoon does best with short contexts (its prompting guide
# prefers single-turn exchanges), not because of the API. The prompt averages about
# 3 characters per token, so 24,000 characters is roughly 8K tokens.
TYPHOON_HISTORY_BUDGET_CHARS = 24000
TYPHOON_HISTORY_MAX_MESSAGES = 40
TYPHOON_SAMPLING = {"temperature": 0.6, "top_p": 0.95, "repetition_penalty": 1.05}

# --- Text-to-speech (PyThaiTTS) -----------------------------------------------

# Model name -> available voices and output sample rate. Single-voice models use [None].
TTS_MODELS = {
    "fastthaig2p": {"voices": ["thai_som"], "sample_rate": 24000},
    "makham": {"voices": ["newvoice_female", "newvoice_male"], "sample_rate": 24000},
    "makham_paradee": {"voices": [None], "sample_rate": 24000},
    "vachana": {"voices": ["th_f_1", "th_m_1", "th_f_2", "th_m_2"], "sample_rate": 22050},
    "khanomtan": {"voices": ["Linda"], "sample_rate": 16000},
    "lunarlist_onnx": {"voices": [None], "sample_rate": 22050},
}

DEFAULT_TTS_MODEL = "makham"
DEFAULT_VOICE = "newvoice_male"

TTS_SPEED_MIN = 0.25
TTS_SPEED_MAX = 1.0
TTS_SPEED_DEFAULT = 1.0

# --- Paths and storage -------------------------------------------------------

DRIVE_MOUNT = "/content/drive"
DRIVE_FOLDER = "PhraFarangThaiTutor"
# Used on Colab when Drive can't be mounted; data there is lost when the runtime resets.
COLAB_FALLBACK_DIR = "/content/PhraFarangThaiTutor"
# Relative to the folder the app is started from (the project folder, where `.env` is read
# too). `.gitignore` excludes it.
LOCAL_DATA_DIR = "pftt-data"
# Overrides LOCAL_DATA_DIR when set in the environment.
DATA_DIR_ENV = "PHRA_FARANG_DATA_DIR"
DB_FILENAME = "phra_farang_thai_tutor.sqlite3"
AUDIO_SUBDIR = "audio"
EXPORTS_SUBDIR = "exports"

# --- Conversation defaults ---------------------------------------------------

DEFAULT_LEVEL = "beginner"
DEFAULT_PARTNER = "senior_monk"
# The name of a built-in type in `data/conversation_types.toml`.
DEFAULT_CONVERSATION_TYPE = "Paying respects to a senior monk"
# The built-in type a past conversation is continued with if its own type was deleted.
FALLBACK_CONVERSATION_TYPE = "Free conversation"

# --- Server ------------------------------------------------------------------

SERVER_NAME = "127.0.0.1"
SERVER_PORT = 7860
# Colab needs a share link: the microphone only works over HTTPS.
COLAB_SHARE = True

# --- Anki export -------------------------------------------------------------

# Fixed IDs, so re-importing an export updates the existing notes instead of duplicating them.
ANKI_MODEL_ID = 1482689626
ANKI_DECK_ID = 1836151023
ANKI_DECK_NAME = "Phra Farang Thai"
ANKI_MODEL_NAME = "Phra Farang Thai"

# The Generate tab's cards (Thai, Transliteration, Translation, Audio) have their own note
# type, so a card with only some fields never overwrites a full vocabulary note. The deck's
# id comes from its name, so each deck name is its own deck.
GENERATED_ANKI_MODEL_ID = 1590431178
GENERATED_ANKI_MODEL_NAME = "Phra Farang Thai (generated)"
GENERATED_DECK_NAME = "Phra Farang Thai::Generated"
# Each exported field is wrapped in a `<div>` with this inline CSS, by part: the Thai
# style is used for the Thai and the Thai example, the English style for the English (or
# translation) and the English example. The export panels can change them, and the
# changes are kept as a preference; an empty style gives a plain `<div>`. The styles
# travel with the notes, so they work on any device the deck is synced to, if the font is
# installed there.
ANKI_PART_STYLES = {
    "thai": "font-family: 'Noto Sans Thai Looped', sans-serif;",
    "romanisation": "",
    "english": "",
}
ANKI_PART_LABELS = {
    "thai": "Thai CSS",
    "romanisation": "Romanisation CSS",
    "english": "English CSS",
}
# Lines sent to the LLM per request when glossing a pasted list.
GENERATE_BATCH_SIZE = 40

# --- Repository --------------------------------------------------------------

GITHUB_REPO = "profound-labs/phra-farang-thai-tutor"
