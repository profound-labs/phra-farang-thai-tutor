"""Text-to-speech with PyThaiTTS: lazy model loading, a disk cache and speed control.

PyThaiTTS, librosa and soundfile are imported only when they are first needed, so importing
the package stays fast and the tests can pass a fake loader. Synthesis output is cached by
(model, voice, speed, text), so playing the same phrase again costs nothing (PRD 4.9-50).
"""

from __future__ import annotations

import hashlib
import importlib.util
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from phra_farang_thai_tutor import settings

logger = logging.getLogger(__name__)

# The value the voice dropdown uses for a single-voice model, which takes no `speaker_idx`.
NO_VOICE = "default"
NO_VOICE_LABEL = "default voice"

# Models whose dependencies are not installed by default, because they are large (Coqui TTS
# pulls in PyTorch and transformers). The value is `(import name, install command)`.
OPTIONAL_DEPENDENCIES: dict[str, tuple[str, str]] = {
    "vachana": ("vachanatts", 'pip install "pythaitts[vachana]"'),
    "khanomtan": (
        "TTS",
        'pip install "phra-farang-thai-tutor[khanomtan]"  '
        '(or: pip install "coqui-tts[cpu]")',
    ),
}


class TTSDependencyError(RuntimeError):
    """A model needs an optional package that is not installed."""


def missing_dependency(model: str) -> str | None:
    """The import name of a missing optional dependency, or None if it is available."""
    requirement = OPTIONAL_DEPENDENCIES.get(model)
    if requirement is None:
        return None
    module, _ = requirement
    try:
        found = importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        found = False
    return None if found else module


def dependency_message(model: str) -> str:
    """A readable, persistent warning with the install command. Empty when nothing is missing."""
    module = missing_dependency(model)
    if module is None:
        return ""
    _, hint = OPTIONAL_DEPENDENCIES[model]
    return (
        f"⚠ {model} needs the optional package “{module}”, which is not installed by default "
        f"because it is large. Install it with: {hint} — then restart the app. "
        "On Colab, run the same command in a cell with a leading “!”."
    )


def _default_loader(name: str) -> Any:
    from pythaitts import TTS

    return TTS(pretrained=name)


def voice_choices(model: str) -> list[tuple[str, str]]:
    """`(label, value)` pairs for the voice dropdown; single-voice models get `NO_VOICE`."""
    voices = settings.TTS_MODELS.get(model, {}).get("voices") or [None]
    return [
        (NO_VOICE_LABEL if voice is None else voice, NO_VOICE if voice is None else voice)
        for voice in voices
    ]


def default_voice(model: str) -> str:
    """`settings.DEFAULT_VOICE` when the model has it, otherwise its first voice."""
    values = [value for _, value in voice_choices(model)]
    if settings.DEFAULT_VOICE in values:
        return settings.DEFAULT_VOICE
    return values[0] if values else NO_VOICE


def normalise_voice(voice: str | None) -> str | None:
    """The UI's `NO_VOICE` (and an empty choice) means "let the model use its only voice"."""
    return None if voice in (None, "", NO_VOICE) else voice


class TTSManager:
    """Loads PyThaiTTS models on first use and keeps them in memory.

    `loader` is replaceable so the tests never download a model.
    """

    def __init__(
        self, audio_dir: str | Path, loader: Callable[[str], Any] | None = None
    ) -> None:
        self.audio_dir = Path(audio_dir)
        self._loader = loader or _default_loader
        self._models: dict[str, Any] = {}
        self._lock = threading.Lock()

    def is_loaded(self, model: str) -> bool:
        with self._lock:
            return model in self._models

    def loaded_models(self) -> list[str]:
        with self._lock:
            return list(self._models)

    def _load(self, model: str) -> Any:
        # The lock is held while loading, so two threads asking for the same model at the
        # same time still download and load it only once.
        with self._lock:
            if model not in self._models:
                logger.info("Loading TTS model %s", model)
                self._models[model] = self._loader(model)
            return self._models[model]

    def cache_path(
        self, text: str, model: str, voice: str | None = None, speed: float = 1.0
    ) -> Path:
        voice = normalise_voice(voice)
        key = f"{model}|{voice}|{speed:.2f}|{text}"
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()
        return self.audio_dir / f"{digest}.wav"

    def synthesize(
        self, text: str, model: str, voice: str | None = None, speed: float = 1.0
    ) -> Path:
        """Return the cached WAV for this phrase, synthesising it first if needed."""
        text = (text or "").strip()
        if not text:
            raise ValueError("Nothing to say: the text is empty.")
        if model not in settings.TTS_MODELS:
            raise ValueError(f"Unknown TTS model: {model}")
        if missing_dependency(model):
            raise TTSDependencyError(dependency_message(model))
        if speed <= 0:
            raise ValueError("Speech speed must be greater than zero.")

        voice = normalise_voice(voice)
        path = self.cache_path(text, model, voice, speed)
        if path.is_file():
            return path

        tts = self._load(model)
        kwargs: dict[str, Any] = {}
        if voice is not None:
            kwargs["speaker_idx"] = voice
        wave = tts.tts(text, return_type="waveform", **kwargs)

        if speed != 1.0:
            wave = _time_stretch(wave, speed)

        import soundfile as sf

        self.audio_dir.mkdir(parents=True, exist_ok=True)
        # Write to a temporary file and rename, so a crash never leaves a half-written WAV
        # that the cache would reuse later.
        tmp = path.with_name(path.name + ".tmp.wav")
        sf.write(tmp, wave, settings.TTS_MODELS[model]["sample_rate"])
        tmp.replace(path)
        return path


def _time_stretch(wave: Any, speed: float) -> Any:
    """Slow down or speed up without changing the pitch (PyThaiTTS has no speed setting)."""
    import librosa
    import numpy as np

    samples = np.asarray(wave)
    if np.issubdtype(samples.dtype, np.integer):
        samples = samples.astype(np.float32) / float(np.iinfo(samples.dtype).max)
    else:
        samples = samples.astype(np.float32)
    return librosa.effects.time_stretch(samples, rate=speed)
