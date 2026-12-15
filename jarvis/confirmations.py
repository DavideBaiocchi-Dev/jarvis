"""Conferme a voce configurabili (config.json -> confirmations, pannello, o a voce).

Ogni azione delicata ha una chiave: se e true Jarvis chiede "Confermo?", se e false
esegue subito e dice solo l'esito. I controlli di sicurezza che non sono conferme
(es. "sono davvero nella chat giusta?") restano sempre attivi.
Il cervello AI passa dalle stesse azioni, quindi non puo saltare le conferme attive.
"""

from jarvis.utils.text import normalize

DEFAULTS = {
    "discord_send": False,       # inviare un messaggio su Discord
    "type_in_app_send": False,   # premere invio dopo "scrivi su <app>: ..."
    "email_send": True,          # inviare una mail
    "shutdown_restart": True,    # spegnere o riavviare il PC
    "sleep": True,               # sospensione
    "empty_bin": True,           # svuotare il cestino
    "browser_purchase": True,    # acquisti, pagamenti, invio moduli nel browser
}

# Come si chiamano a voce ("togli la conferma per Discord")
SPOKEN = {
    "discord_send": ["discord", "messaggi di discord", "messaggi discord"],
    "type_in_app_send": ["app", "scrivere nelle app", "invio nelle app", "programmi", "claude"],
    "email_send": ["mail", "email", "e mail", "posta", "le mail"],
    "shutdown_restart": ["spegnimento", "spegnere", "riavvio", "riavviare", "spegnimento e riavvio"],
    "sleep": ["sospensione", "standby"],
    "empty_bin": ["cestino", "svuota cestino"],
    "browser_purchase": ["acquisti", "acquisto", "pagamenti", "browser", "comprare"],
}

LABELS = {
    "discord_send": "invio su Discord",
    "type_in_app_send": "invio nelle app",
    "email_send": "invio delle mail",
    "shutdown_restart": "spegnimento e riavvio",
    "sleep": "sospensione",
    "empty_bin": "svuotamento del cestino",
    "browser_purchase": "acquisti nel browser",
}


def required(config: dict, key: str) -> bool:
    values = config.get("confirmations", {})
    return bool(values.get(key, DEFAULTS.get(key, True)))


def ask(ctx, key: str, question: str) -> bool:
    """True se si puo procedere: conferma spenta, oppure "si" detto a voce."""
    if not required(ctx.config, key):
        return True
    return bool(ctx.confirm(question))


def key_from_speech(text: str) -> str | None:
    """'la conferma per discord' -> 'discord_send'."""
    norm = normalize(text)
    best, best_len = None, 0
    for key, names in SPOKEN.items():
        for name in names:
            n = normalize(name)
            if n and (f" {n} " in f" {norm} ") and len(n) > best_len:
                best, best_len = key, len(n)
    return best
