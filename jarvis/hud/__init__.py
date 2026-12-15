"""Interfaccia 3D stile film: una sfera/reattore in sovrimpressione sullo schermo.

- jarvis/hud/hub.py      (dentro Jarvis) inoltra gli eventi alla finestra e la avvia;
- jarvis/hud/__main__.py (processo a parte) la finestra trasparente, sempre davanti, che non prende i clic;
- jarvis/hud/static/     la pagina con la sfera in Three.js, i widget e le schede.

La finestra e un processo separato: se si chiude o si blocca, Jarvis continua a funzionare.
"""

DEFAULTS: dict = {
    "enabled": True,
    "position": "bottom-right",   # center | top | bottom | left | right | top-left | top-right | bottom-left | bottom-right
    "size": 300,                  # diametro della sfera in pixel
    "opacity": 0.95,
    "widgets": True,              # CPU, GPU, RAM, ora e meteo intorno alla sfera
    "cards": True,                # schede olografiche per meteo, mail, speed test...
    "captions": True,             # quello che dici e la risposta, sotto la sfera
    "boot_animation": True,       # sequenza di avvio "Sistemi online"
    "fps": 30,
    "hide_fullscreen": True,      # si nasconde con giochi e video a schermo intero
    "hide_from_capture": True,    # screenshot, Strumento di cattura e registrazioni non vedono l'HUD
    "card_seconds": 8,
    "caption_seconds": 5,
    "idle_visible": False,        # True = la sfera resta visibile (piccola e tenue) anche a riposo
}

POSITIONS = ("center", "top", "bottom", "left", "right", "top-left", "top-right", "bottom-left", "bottom-right",
             "fullscreen")


def settings(config: dict) -> dict:
    out: dict = dict(DEFAULTS)
    out.update({k: v for k, v in config.get("hud", {}).items() if not k.startswith("_")})
    if out["position"] not in POSITIONS:
        out["position"] = DEFAULTS["position"]
    out["size"] = max(160, min(700, int(out["size"])))
    out["opacity"] = max(0.2, min(1.0, float(out["opacity"])))
    out["fps"] = max(10, min(60, int(out["fps"])))
    return out


def content_box(position: str, size: int, screen: tuple[int, int, int, int]) -> tuple[int, int, int, int, int]:
    """Riquadro di sfera e widget DENTRO la finestra, che copre tutto il monitor (x, y relativi al monitor),
    piu il diametro della sfera da usare.

    "fullscreen": il riquadro e tutto il monitor e la sfera e la piu grande che ci sta (al massimo 700).
    """
    if position == "fullscreen":
        sw, sh = screen[2], screen[3]
        return 0, 0, sw, sh, max(160, min(700, int(min(sw / 2.6, sh / 2.5))))
    x, y, w, h = window_geometry(position, size, screen)
    return x - screen[0], y - screen[1], w, h, size


def window_geometry(position: str, size: int, screen: tuple[int, int, int, int], margin: int = 24) -> tuple[int, int, int, int]:
    """(x, y, larghezza, altezza) del riquadro dell'HUD sullo schermo (x, y, w, h) dato."""
    sx, sy, sw, sh = screen
    w, h = int(size * 2.6), int(size * 2.5)
    w, h = min(w, sw), min(h, sh)
    cx = {"left": sx + margin, "right": sx + sw - w - margin}.get(position.split("-")[-1], sx + (sw - w) // 2)
    cy = {"top": sy + margin, "bottom": sy + sh - h - margin - 40}.get(position.split("-")[0], sy + (sh - h) // 2)
    if position in ("left", "right"):
        cy = sy + (sh - h) // 2
    if position in ("top", "bottom"):
        cx = sx + (sw - w) // 2
    return cx, cy, w, h
