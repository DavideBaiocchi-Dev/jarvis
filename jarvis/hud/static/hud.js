// HUD di Jarvis: riceve gli eventi da Jarvis (Server-Sent Events) e anima sfera, widget, didascalie e schede.
import { createSphere } from "./sphere.js";
import { renderCard, tickCountdowns } from "./cards.js";

const token = new URLSearchParams(location.search).get("token") || "";
const $ = (sel) => document.querySelector(sel);
const hudEl = $("#hud");
const sphere = createSphere($("#sphere"));

let cfg = {
  position: "bottom-right", size: 300, opacity: 0.95, widgets: true, cards: true, captions: true,
  boot_animation: true, fps: 30, hide_fullscreen: true, card_seconds: 8, caption_seconds: 5, idle_visible: false,
};
let inConversation = false;
let hideTimer = null;
let suppressed = false;

// ---------------------------------------------------------------------- //
// Impostazioni (pannello o voce): dimensioni, posizione, cosa mostrare
// ---------------------------------------------------------------------- //
function applyConfig(next) {
  cfg = { ...cfg, ...next };
  const root = document.documentElement.style;
  root.setProperty("--s", cfg.size + "px");
  root.setProperty("--opacity", cfg.opacity);
  hudEl.classList.toggle("widgets-on", !!cfg.widgets);
  hudEl.classList.toggle("cards-on", !!cfg.cards);
  hudEl.classList.toggle("captions-on", !!cfg.captions);
  hudEl.classList.toggle("fullscreen", cfg.position === "fullscreen");
  sphere.setFps(cfg.fps);
  sphere.resize();
  if (window.pywebview && window.pywebview.api) {
    // La finestra copre tutto lo schermo: sfera e widget vanno nel riquadro scelto (posizione e dimensione)
    window.pywebview.api.place(cfg.position, cfg.size, cfg.hide_fullscreen).then((box) => {
      if (!Array.isArray(box) || box.length < 4) return;
      const [x, y, w, h, s] = box;
      Object.assign(hudEl.style, { inset: "auto", left: x + "px", top: y + "px", width: w + "px", height: h + "px" });
      if (s) document.documentElement.style.setProperty("--s", s + "px"); // a schermo intero la sfera cresce
      sphere.resize();
    }).catch(() => {});
  }
  if (cfg.idle_visible && sphere.state === "hidden") setVisible("idle");
}
window.addEventListener("pywebviewready", () => applyConfig({}));

// ---------------------------------------------------------------------- //
// Visibilita: la sfera compare con "Jarvis" e si dissolve a fine conversazione
// ---------------------------------------------------------------------- //
function show() {
  clearTimeout(hideTimer);
  hudEl.classList.remove("hidden");
  hudEl.classList.add("active");
}

function scheduleHide(ms) {
  clearTimeout(hideTimer);
  hideTimer = setTimeout(() => {
    if (inConversation) return;
    if (cfg.idle_visible) { sphere.setState("idle"); hudEl.classList.remove("active"); return; }
    sphere.setState("dissolve");
    hudEl.classList.remove("active");
    hudEl.classList.add("hidden");
  }, ms);
}

function setVisible(state) {
  show();
  sphere.setState(state);
}

function onState(state) {
  switch (state) {
    case "wake": setVisible("wake"); setTimeout(() => sphere.state === "wake" && sphere.setState("listening"), 700); break;
    case "listening": setVisible("listening"); break;
    case "thinking": setVisible("thinking"); break;
    case "speaking": setVisible("speaking"); break;
    case "idle":
      // Comando singolo (senza conversazione): si resta visibili il tempo di leggere la risposta
      if (!inConversation) { sphere.setState("listening"); scheduleHide(cfg.caption_seconds * 1000); }
      break;
    case "conversation_end": scheduleHide(1200); break;
  }
}

// ---------------------------------------------------------------------- //
// Widget: CPU, GPU, RAM, temperatura, ora, meteo
// ---------------------------------------------------------------------- //
function setGauge(key, value, label, hotAt) {
  const el = document.querySelector(`.gauge[data-key="${key}"]`);
  if (!el) return;
  const v = typeof value === "number" ? Math.max(0, Math.min(100, value)) : null;
  el.querySelector(".value").style.strokeDashoffset = v === null ? 264 : 264 * (1 - v / 100);
  el.querySelector("b").textContent = v === null ? "--" : label;
  el.classList.toggle("hot", v !== null && v >= hotAt);
}

function onStats(s) {
  setGauge("cpu", s.cpu, `${s.cpu}%`, 90);
  setGauge("ram", s.ram, `${s.ram}%`, 90);
  setGauge("gpu", s.gpu ? s.gpu.util : null, s.gpu ? `${s.gpu.util}%` : "--", 95);
  setGauge("temp", s.gpu ? s.gpu.temp : null, s.gpu ? `${s.gpu.temp}°` : "--", 80);
  if (s.weather) {
    $("#weather .temp").textContent = `${s.weather.temp}°`;
    $("#weather .desc").textContent = `${s.weather.city} · ${s.weather.desc}`;
  }
}

const DAYS = ["dom", "lun", "mar", "mer", "gio", "ven", "sab"];
function tickClock() {
  const d = new Date();
  $("#clock .time").textContent = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  $("#clock .date").textContent = `${DAYS[d.getDay()]} ${d.getDate()}/${d.getMonth() + 1}`;
  tickCountdowns($("#cards"));
}
setInterval(tickClock, 1000);
tickClock();

// ---------------------------------------------------------------------- //
// Didascalie e schede
// ---------------------------------------------------------------------- //
const captionTimers = {};

// La risposta di Jarvis arriva ("said") prima che la voce sia pronta: la voce online va scaricata e
// preparata, e ci vogliono un paio di secondi. La scritta aspetta l'inizio dell'audio ("speech"),
// o la fine del parlato se l'audio non c'e (Jarvis muto, voce non riuscita).
let pendingSaid = null;
let pendingTimer = null;
function holdSaid(text) {
  flushSaid(); // una risposta precedente mai detta si mostra subito, non si perde
  pendingSaid = text;
  pendingTimer = setTimeout(flushSaid, 15000); // riserva: la voce online ha comunque un tempo massimo
}
function flushSaid() {
  clearTimeout(pendingTimer);
  if (pendingSaid !== null && cfg.captions) caption("jarvis", pendingSaid);
  pendingSaid = null;
}

function caption(which, text) {
  const el = $(`#captions .${which}`);
  el.textContent = text;
  el.classList.add("on");
  clearTimeout(captionTimers[which]);
  captionTimers[which] = setTimeout(() => el.classList.remove("on"), cfg.caption_seconds * 1000);
}

function showCard(kind, data) {
  if (!cfg.cards) return;
  const box = $("#cards");
  const card = renderCard(kind, data);
  box.prepend(card);
  while (box.children.length > 2) box.lastChild.remove(); // al massimo due schede insieme
  show();
  if (sphere.state === "hidden" || sphere.state === "dissolve") sphere.setState("listening");
  const seconds = kind === "timer" ? Math.min(20, cfg.card_seconds * 1.5) : cfg.card_seconds;
  setTimeout(() => {
    card.classList.add("out");
    setTimeout(() => card.remove(), 650);
  }, seconds * 1000);
  scheduleHide((seconds + 1) * 1000);
}

// ---------------------------------------------------------------------- //
// Sequenza di avvio da film
// ---------------------------------------------------------------------- //
function boot(text) {
  if (!cfg.boot_animation) return;
  show();
  sphere.setState("boot");
  hudEl.classList.remove("widgets-on");
  setTimeout(() => hudEl.classList.toggle("widgets-on", !!cfg.widgets), 1400); // i widget si "caricano" dopo
  const el = $("#boot-text");
  const full = (text || "SISTEMI ONLINE").toUpperCase();
  el.textContent = "";
  el.classList.add("on");
  let i = 0;
  const type = setInterval(() => {
    el.textContent = full.slice(0, ++i);
    if (i >= full.length) clearInterval(type);
  }, 55);
  setTimeout(() => { el.classList.remove("on"); sphere.setState("listening"); scheduleHide(2500); }, 4200);
}

// ---------------------------------------------------------------------- //
// Collegamento a Jarvis
// ---------------------------------------------------------------------- //
function handle(msg) {
  const d = msg.data || {};
  switch (msg.event) {
    case "hud_config": applyConfig(d); break;
    case "state":
      if (d.state !== "speaking") flushSaid(); // ha finito di parlare (o non ha parlato affatto)
      onState(d.state);
      break;
    case "conversation":
      inConversation = !!d.active;
      if (inConversation) show(); else scheduleHide(1500);
      break;
    case "heard": if (cfg.captions) caption("you", d.text); break;
    case "said": holdSaid(d.text); break;
    case "speech": flushSaid(); sphere.setSpeech(d.levels, d.fps); break;
    case "stats": onStats(d); break;
    case "card": showCard(d.kind, d.data); break;
    case "boot": boot(d.text); break;
  }
}

function connect() {
  const es = new EventSource(`/api/events?token=${encodeURIComponent(token)}`);
  es.onmessage = (e) => { try { handle(JSON.parse(e.data)); } catch (err) { console.error(err); } };
  es.onerror = () => { es.close(); setTimeout(connect, 3000); }; // Jarvis riavviato: ci si ricollega
}
connect();

// Chiamato dalla finestra quando parte un gioco o un video a schermo intero
window.hud = {
  setSuppressed(on) {
    suppressed = on;
    hudEl.classList.toggle("suppressed", on);
    sphere.setSuppressed(on);
  },
  get suppressed() { return suppressed; },
};
