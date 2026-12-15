"""Calcoli a voce, percentuali, conversioni di unita e di valute."""

import ast
import json
import math
import operator
import re
import urllib.request

from jarvis.actions.base import ActionResult
from jarvis.skills import skill
from jarvis.utils.numbers import words_to_digits

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _eval(node):
    """Valuta solo numeri e operazioni aritmetiche (niente codice arbitrario)."""
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("troppo grande")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "sqrt" and len(node.args) == 1:
        return math.sqrt(_eval(node.args[0]))
    raise ValueError("espressione non valida")


def _to_expression(text: str) -> str:
    # "per cento" prima dei numeri, altrimenti "cento" diventa 100 e "per" una moltiplicazione
    t = " " + words_to_digits(re.sub(r"\bper ?cento\b", " % ", text.lower())) + " "
    t = re.sub(r"(\d),(\d)", r"\1.\2", t)
    t = t.replace("x", " * ")
    rules = [
        (r"\bradice (quadrata )?di (\d+(?:\.\d+)?)", r" sqrt(\2) "),
        (r"\b(\d+(?:\.\d+)?) ?(per cento|percento|%) (di|del|della|dello) (\d+(?:\.\d+)?)", r" (\1*\4/100) "),
        (r"\bal quadrato\b", " ** 2 "), (r"\bal cubo\b", " ** 3 "), (r"\belevato (a|alla) ", " ** "),
        (r"\bper\b|\bmoltiplicato( per)?\b|\bvolte\b", " * "), (r"\bdiviso( per)?\b|\bfratto\b", " / "),
        (r"\bpiu\b|\bpiù\b|\be\b", " + "), (r"\bmeno\b", " - "), (r"\bmodulo\b|\bresto di\b", " % "),
    ]
    for pattern, repl in rules:
        t = re.sub(pattern, repl, t)
    t = re.sub(r"[^\d+\-*/%().\ssqrt]", " ", t)
    return " ".join(t.split())


def _say_number(x: float) -> str:
    if abs(x - round(x)) < 1e-9:
        return f"{int(round(x)):,}".replace(",", ".")
    s = f"{x:.4f}".rstrip("0").rstrip(".")
    return s.replace(".", ",")


def _has_number(m) -> bool:
    """La frase deve contenere davvero un calcolo ("quanto e lontano Roma" no)."""
    return any(ch.isdigit() for ch in words_to_digits(m.group("e")))


@skill("calc",
       r"(quanto fa|quanto viene|calcola|calcolami|fai il calcolo|quant e|quanto e|risultato di) (?P<e>.+)",
       r"(?P<e>\d.+ (per|diviso|piu|meno|x|elevato|al quadrato|al cubo).*)",
       check=_has_number)
def calc(m, raw, ctx):
    expr = _to_expression(m.group("e"))
    try:
        value = _eval(ast.parse(expr, mode="eval"))
    except (SyntaxError, ValueError, ZeroDivisionError, TypeError, OverflowError):
        return ActionResult(False, "Non riesco a fare questo calcolo.")
    return ActionResult(True, f"Fa {_say_number(value)}.")


# ---------------------------------------------------------------------- #
# Conversioni
# ---------------------------------------------------------------------- #
_UNITS = {  # nome -> (grandezza, fattore verso l'unita base)
    "chilometri": ("len", 1000), "km": ("len", 1000), "chilometro": ("len", 1000),
    "metri": ("len", 1), "metro": ("len", 1), "centimetri": ("len", 0.01), "centimetro": ("len", 0.01),
    "millimetri": ("len", 0.001), "miglia": ("len", 1609.344), "miglio": ("len", 1609.344),
    "piedi": ("len", 0.3048), "piede": ("len", 0.3048), "pollici": ("len", 0.0254), "pollice": ("len", 0.0254),
    "iarde": ("len", 0.9144), "yard": ("len", 0.9144),
    "chili": ("mass", 1000), "chilo": ("mass", 1000), "chilogrammi": ("mass", 1000), "kg": ("mass", 1000),
    "grammi": ("mass", 1), "grammo": ("mass", 1), "libbre": ("mass", 453.592), "libbra": ("mass", 453.592),
    "once": ("mass", 28.3495), "oncia": ("mass", 28.3495), "tonnellate": ("mass", 1e6),
    "litri": ("vol", 1), "litro": ("vol", 1), "millilitri": ("vol", 0.001), "galloni": ("vol", 3.78541),
    "gallone": ("vol", 3.78541),
    "secondi": ("time", 1), "minuti": ("time", 60), "ore": ("time", 3600), "giorni": ("time", 86400),
    "settimane": ("time", 604800), "anni": ("time", 31557600),
    "gigabyte": ("data", 1e9), "giga": ("data", 1e9), "megabyte": ("data", 1e6), "mega": ("data", 1e6),
    "terabyte": ("data", 1e12), "tera": ("data", 1e12), "kilobyte": ("data", 1e3),
    "kmh": ("speed", 1 / 3.6), "chilometri orari": ("speed", 1 / 3.6), "chilometri all ora": ("speed", 1 / 3.6),
    "miglia orarie": ("speed", 0.44704), "miglia all ora": ("speed", 0.44704), "nodi": ("speed", 0.514444),
}
_TEMPS = {"celsius": "C", "gradi celsius": "C", "gradi": "C", "centigradi": "C", "fahrenheit": "F", "kelvin": "K"}
_CURRENCIES = {
    "euro": "EUR", "dollari": "USD", "dollaro": "USD", "dollari americani": "USD", "sterline": "GBP",
    "sterlina": "GBP", "yen": "JPY", "franchi": "CHF", "franchi svizzeri": "CHF", "yuan": "CNY",
    "dollari canadesi": "CAD", "dollari australiani": "AUD", "rubli": "RUB", "zloty": "PLN", "corone": "SEK",
}


def _convert_temp(v: float, a: str, b: str) -> float:
    c = v if a == "C" else (v - 32) * 5 / 9 if a == "F" else v - 273.15
    return c if b == "C" else c * 9 / 5 + 32 if b == "F" else c + 273.15


def _lookup(name: str, table: dict):
    name = name.strip()
    if name in table:
        return table[name]
    if name.endswith("i") and name[:-1] + "o" in table:
        return table[name[:-1] + "o"]
    return None


@skill("convert",
       r"(quanti|quante|quanto) (?P<to>[a-z ]+?) (sono|fanno|ci sono in|valgono) (?P<n>[\d.,]+|\w+) (?P<frm>[a-z ]+)",
       r"(converti|convertimi|trasforma) (?P<n>[\d.,]+|\w+) (?P<frm>[a-z ]+?) in (?P<to>[a-z ]+)",
       r"(?P<n>[\d.,]+) (?P<frm>[a-z ]+?) in (?P<to>[a-z ]+)")
def convert(m, raw, ctx):
    n_text = words_to_digits(m.group("n")).replace(",", ".")
    try:
        value = float(n_text)
    except ValueError:
        return ActionResult(False, "Non ho capito il numero da convertire.")
    frm, to = m.group("frm").strip(), m.group("to").strip()

    cur_a, cur_b = _lookup(frm, _CURRENCIES), _lookup(to, _CURRENCIES)
    if cur_a and cur_b:
        try:
            url = f"https://api.frankfurter.app/latest?amount={value}&from={cur_a}&to={cur_b}"
            with urllib.request.urlopen(url, timeout=6) as r:
                rate = json.load(r)["rates"][cur_b]
            return ActionResult(True, f"{_say_number(value)} {frm} sono {_say_number(round(rate, 2))} {to}.")
        except Exception:  # noqa: BLE001
            return ActionResult(False, "Non riesco a leggere il cambio adesso.")

    t_a, t_b = _lookup(frm, _TEMPS), _lookup(to, _TEMPS)
    if t_a and t_b:
        return ActionResult(True, f"{_say_number(value)} {frm} sono {_say_number(round(_convert_temp(value, t_a, t_b), 1))} {to}.")

    u_a, u_b = _lookup(frm, _UNITS), _lookup(to, _UNITS)
    if not (u_a and u_b) or u_a[0] != u_b[0]:
        return ActionResult(False, f"Non so convertire {frm} in {to}.")
    result = value * u_a[1] / u_b[1]
    return ActionResult(True, f"{_say_number(value)} {frm} sono {_say_number(round(result, 3))} {to}.")
