"""Entry point: load the config, set up the parts and launch the Gradio app.

Locally this is run by the `phra-farang-thai-tutor` console script or
`python -m phra_farang_thai_tutor`. On Colab it is imported and called inside the
notebook kernel, because Colab secrets and the Drive mount only work there.
"""

from __future__ import annotations

from phra_farang_thai_tutor import settings


def main(mount_drive: bool = True, share: bool | None = None) -> None:
    from phra_farang_thai_tutor.config import load_config
    from phra_farang_thai_tutor.prompts import builtin_conversation_types
    from phra_farang_thai_tutor.storage import Storage
    from phra_farang_thai_tutor.tts import TTSManager
    from phra_farang_thai_tutor.ui import build_ui, launch_kwargs

    config = load_config(mount_drive=mount_drive)
    for w in config.warnings:
        print(f"Warning: {w}", flush=True)
    print(f"Data folder: {config.data_dir}", flush=True)

    storage = Storage(config.db_path)  # creates or migrates the schema
    storage.seed_builtin_types(builtin_conversation_types())
    # Models are downloaded and loaded only when a phrase is first spoken.
    tts = TTSManager(config.audio_dir)

    demo = build_ui(config, storage=storage, tts=tts)
    extra = launch_kwargs(demo)

    if config.in_colab:
        demo.launch(
            share=settings.COLAB_SHARE if share is None else share,
            debug=True,  # keeps the cell running and shows the logs
            **extra,
        )
    else:
        demo.launch(
            server_name=settings.SERVER_NAME,
            server_port=settings.SERVER_PORT,
            share=bool(share),
            **extra,
        )


if __name__ == "__main__":
    main()
