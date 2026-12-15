"""Avvio di Jarvis.

    python main.py            -> modalità voce (microfono + Whisper)
    python main.py --testo    -> scrivi i comandi da tastiera (prova senza microfono)
    python main.py --muto     -> non parla, scrive solo le risposte
    python main.py --microfoni -> elenca i microfoni disponibili
    python main.py --storia   -> riepilogo dei comandi registrati (cosa usi di piu, errori)
"""

import argparse
import logging
import os
import sys

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from jarvis.config import ConfigError, load_config


def main() -> int:
    parser = argparse.ArgumentParser(description="Jarvis, assistente vocale per Windows")
    parser.add_argument("--testo", action="store_true", help="comandi da tastiera invece che a voce")
    parser.add_argument("--muto", action="store_true", help="niente sintesi vocale, solo testo")
    parser.add_argument("--microfoni", action="store_true", help="elenca i microfoni ed esce")
    parser.add_argument("--storia", action="store_true", help="riepilogo dei comandi registrati ed esce")
    parser.add_argument("--config", help="percorso di un config.json alternativo")
    parser.add_argument("-v", "--verbose", action="store_true", help="log dettagliati")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # faster-whisper e le sue librerie sono molto loquaci a livello INFO
    for noisy in ("faster_whisper", "httpx", "httpx2", "huggingface_hub", "comtypes"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    if args.microfoni:
        import sounddevice as sd

        print(sd.query_devices())
        print("\nMetti il numero del microfono in config.json -> audio.device")
        return 0

    try:
        config = load_config(args.config)
    except ConfigError as e:
        print(f"Errore di configurazione: {e}")
        return 1

    from jarvis.memory.history import History, summarize

    history_cfg = config.get("history", {})
    if args.storia:
        print(summarize(History(history_cfg).load()))
        return 0

    from jarvis.app import build_voice_assistant, make_history, start_browser_bridge
    from jarvis.assistant import Assistant
    from jarvis.tts.speaker import Speaker

    speaker = Speaker(config["tts"], enabled=not args.muto)

    if args.testo:
        def hear_text(timeout):
            try:
                return input("Tu: ").strip()
            except EOFError:
                return "esci"

        assistant = Assistant(config, hear_text, speaker, require_wake_word=False,
                              history=make_history(config, "text"))
        start_browser_bridge(config)
        print("Modalità testo: scrivi un comando (es. 'apri discord'), 'esci' per uscire.")
        assistant.run()
        return 0

    # Modalità voce
    assistant, listener = build_voice_assistant(config, speaker, on_status=print)
    print(f"Soglia microfono: {listener.threshold:.4f}. Di' \"Jarvis, apri YouTube\". Ctrl+C per uscire.")
    try:
        assistant.run()
    except KeyboardInterrupt:
        print("\nChiuso.")
    finally:
        listener.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
