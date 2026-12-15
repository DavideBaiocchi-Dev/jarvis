// Estensione Jarvis: riceve i comandi da Jarvis (sul tuo PC, 127.0.0.1) e li esegue
// nelle tue schede di Chrome. Non manda niente a nessun altro server.
//
// Regole rispettate anche qui:
// - niente scrittura nei campi password;
// - i clic su "Acquista", "Paga", "Invia"... li conferma Jarvis a voce prima di farli;
// - captcha e controlli antibot: si segnalano a Jarvis, mai superati da soli.

// Porta di Jarvis: la stessa di config.json -> browser.bridge_port.
// Si cambia dalle opzioni dell'estensione (tasto destro sull'icona > Opzioni), senza toccare il codice.
const DEFAULT_PORT = 47115;
let port = DEFAULT_PORT;
const portReady = chrome.storage.local.get({ port: DEFAULT_PORT })
  .then(({ port: saved }) => { port = Number(saved) || DEFAULT_PORT; })
  .catch(() => {});
const VERSION = chrome.runtime.getManifest().version;
let ws = null;
let retryMs = 2000;

// ---------------------------------------------------------------------------
// Collegamento con Jarvis
// ---------------------------------------------------------------------------
function setBadge(on) {
  chrome.action.setBadgeText({ text: on ? "" : "off" });
  chrome.action.setBadgeBackgroundColor({ color: "#888" });
  chrome.action.setTitle({ title: on ? "Jarvis: collegato" : "Jarvis: non collegato (Jarvis è acceso?)" });
}

async function connect() {
  await portReady; // al risveglio del service worker la porta salvata va letta prima di collegarsi
  if (ws && (ws.readyState === WebSocket.CONNECTING || ws.readyState === WebSocket.OPEN)) return;
  try {
    ws = new WebSocket(`ws://127.0.0.1:${port}`);
  } catch (e) {
    scheduleRetry();
    return;
  }
  ws.onopen = () => {
    retryMs = 2000;
    setBadge(true);
    ws.send(JSON.stringify({ type: "hello", version: VERSION }));
  };
  ws.onmessage = async (event) => {
    let msg;
    try { msg = JSON.parse(event.data); } catch { return; }
    if (msg.type !== "request") return;
    let reply;
    try {
      const data = await handle(msg);
      reply = { type: "reply", id: msg.id, ok: true, data: data ?? null };
    } catch (err) {
      reply = { type: "reply", id: msg.id, ok: false, error: String((err && err.message) || err) };
    }
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(reply));
  };
  ws.onclose = () => { ws = null; setBadge(false); scheduleRetry(); };
  ws.onerror = () => {};
}

function scheduleRetry() {
  setTimeout(connect, retryMs);
  retryMs = Math.min(retryMs * 2, 30000); // Jarvis spento: si riprova piano piano
}

// Il service worker di Chrome si addormenta: un ping ogni 20 s lo tiene sveglio
// finche Jarvis e collegato, e la sveglia ogni 30 s lo ricollega se serve.
setInterval(() => { if (ws && ws.readyState === WebSocket.OPEN) ws.send('{"type":"ping"}'); }, 20000);
chrome.alarms.create("jarvis-keepalive", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(connect);
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
setBadge(false);

connect();

// Se la porta cambia nelle opzioni ci si ricollega subito.
chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "local" || !changes.port) return;
  port = Number(changes.port.newValue) || DEFAULT_PORT;
  retryMs = 2000;
  if (ws) ws.close(); // onclose -> scheduleRetry -> connect sulla nuova porta
  else connect();
});

// ---------------------------------------------------------------------------
// Schede
// ---------------------------------------------------------------------------
async function activeTab() {
  let [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab) [tab] = await chrome.tabs.query({ active: true });
  if (!tab) tab = await chrome.tabs.create({});
  return tab;
}

function isBlank(tab) {
  const u = tab.url || tab.pendingUrl || "";
  return u === "" || u === "about:blank" || u.startsWith("chrome://newtab") || u.startsWith("chrome://new-tab-page");
}

async function focusTab(tab) {
  await chrome.tabs.update(tab.id, { active: true });
  await chrome.windows.update(tab.windowId, { focused: true });
}

function waitComplete(tabId, timeoutMs = 20000) {
  return new Promise((resolve) => {
    const done = () => { chrome.tabs.onUpdated.removeListener(listener); clearTimeout(timer); resolve(); };
    const listener = (id, info) => { if (id === tabId && info.status === "complete") done(); };
    const timer = setTimeout(done, timeoutMs);
    chrome.tabs.onUpdated.addListener(listener);
    chrome.tabs.get(tabId).then((t) => { if (t.status === "complete" && !t.pendingUrl) {} }).catch(done);
  });
}

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

async function tabInfo(tabId) {
  const t = await chrome.tabs.get(tabId);
  return { id: t.id, url: t.url || t.pendingUrl || "", title: t.title || "" };
}

async function runInTab(func, args = []) {
  const tab = await activeTab();
  const url = tab.pendingUrl || tab.url || "";
  if (/^(chrome|edge|about|chrome-extension|devtools):/.test(url) || url.startsWith("https://chromewebstore.google.com")) {
    throw new Error("restricted_page");
  }
  // injectImmediately: non aspettare che la pagina sia "ferma" (captcha e siti pesanti non lo diventano mai)
  const [res] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func, args, injectImmediately: true });
  return res ? res.result : null;
}

// ---------------------------------------------------------------------------
// Comandi
// ---------------------------------------------------------------------------
async function handle(msg) {
  switch (msg.op) {
    case "state": {
      const tab = await activeTab();
      return tabInfo(tab.id);
    }
    case "navigate": {
      let tab = await activeTab();
      if (msg.new_tab && !isBlank(tab)) {
        tab = await chrome.tabs.create({ url: msg.url, active: true, windowId: tab.windowId });
      } else {
        await chrome.tabs.update(tab.id, { url: msg.url, active: true });
      }
      await focusTab(tab);
      // Non si aspetta il caricamento completo (certi siti non finiscono mai): basta che sia partito
      await waitComplete(tab.id, 5000);
      return tabInfo(tab.id);
    }
    case "focus_site": {
      // Porta davanti la scheda gia aperta del sito (es. Claude con la tua conversazione); se non c'e la apre
      const tabs = (await chrome.tabs.query({})).filter((t) => {
        try { return new URL(t.url).hostname.includes(msg.domain); } catch { return false; }
      });
      let tab = tabs.find((t) => t.active) || tabs[0];
      if (tab) {
        await focusTab(tab);
      } else {
        const current = await activeTab();
        tab = isBlank(current)
          ? await chrome.tabs.update(current.id, { url: msg.url, active: true })
          : await chrome.tabs.create({ url: msg.url, active: true, windowId: current.windowId });
        await focusTab(tab);
        await waitComplete(tab.id, 8000);
      }
      return tabInfo(tab.id);
    }
    case "wait_change": {
      // Siti come YouTube cambiano pagina senza ricaricarla: si guarda indirizzo e titolo
      const tab = await activeTab();
      const end = Date.now() + (msg.timeout_ms || 8000);
      let urlChanged = false;
      while (Date.now() < end) {
        const t = await chrome.tabs.get(tab.id);
        if ((t.url || t.pendingUrl) !== msg.old_url) urlChanged = true;
        if (urlChanged && t.title && t.title !== msg.old_title && t.status === "complete") break;
        await sleep(250);
      }
      return { changed: urlChanged, ...(await tabInfo(tab.id)) };
    }
    case "back":
    case "forward": {
      const t = await activeTab();
      try {
        await (msg.op === "back" ? chrome.tabs.goBack(t.id) : chrome.tabs.goForward(t.id));
      } catch {
        // Con le pagine "a pezzi" (YouTube) a volte serve la cronologia della pagina stessa
        await runInTab(msg.op === "back" ? () => history.back() : () => history.forward());
      }
      await sleep(900);
      return tabInfo(t.id);
    }
    case "reload": { const t = await activeTab(); await chrome.tabs.reload(t.id); await waitComplete(t.id); return tabInfo(t.id); }
    case "new_tab": {
      const t = await activeTab();
      const nt = await chrome.tabs.create({ active: true, windowId: t.windowId });
      await focusTab(nt);
      return tabInfo(nt.id);
    }
    case "close_tab": {
      if (msg.domain) {
        const tabs = (await chrome.tabs.query({})).filter((t) => {
          try { return new URL(t.url).hostname.includes(msg.domain); } catch { return false; }
        });
        if (tabs.length) await chrome.tabs.remove(tabs.map((t) => t.id));
        return { closed: tabs.length };
      }
      const t = await activeTab();
      await chrome.tabs.remove(t.id);
      return { closed: 1 };
    }
    case "find_results": return runInTab(pageFindResults, [msg.selectors || [], msg.index]);
    case "find_clickable": return runInTab(pageFindClickable, [msg.text]);
    case "find_link": return runInTab(pageFindLink, [msg.text]);
    case "click_marked": return runInTab(pageClickMarked);
    case "type_text": return runInTab(pageTypeText, [msg.text]);
    case "press_enter": return runInTab(pagePressEnter);
    case "submit_form": return runInTab(pageSubmitForm);
    case "scroll": return runInTab(pageScroll, [msg.dy || 800]);
    case "read": return runInTab(pageRead, [msg.what || "page"]);
    case "media_toggle": return runInTab(pageMediaToggle, [msg.mode || "toggle"]);
    case "video_volume": return videoVolume(msg.delta, msg.set);
    case "record_start": return recordStart();
    case "record_stop": return recordStop();
    case "replay_click": return replayInTab(pageReplayClick, [msg.target || {}, msg.timeout_ms || 6000]);
    case "replay_type": return replayInTab(pageReplayType, [msg.target || {}, msg.text || "", msg.timeout_ms || 6000]);
    case "check_blocked": return runInTab(pageCheckBlocked);
    case "reject_consent": return runInTab(pageRejectConsent);
    default: throw new Error("unknown_op");
  }
}

// Volume del video che sta suonando (anche in una scheda dietro): prima le schede che fanno audio
async function videoVolume(delta, set) {
  const audible = await chrome.tabs.query({ audible: true });
  const tabs = audible.length ? audible : [await activeTab()];
  for (const tab of tabs) {
    const url = tab.url || "";
    if (/^(chrome|edge|about|chrome-extension|devtools):/.test(url)) continue;
    try {
      // world MAIN: serve per usare il lettore di YouTube (movie_player), che tiene allineata la sua barra
      const [res] = await chrome.scripting.executeScript({
        target: { tabId: tab.id }, func: pageVideoVolume, args: [delta ?? null, set ?? null], world: "MAIN",
      });
      if (res && res.result) return { ...res.result, title: tab.title || "" };
    } catch (e) { /* scheda non accessibile: si prova la prossima */ }
  }
  return null;
}

// ---------------------------------------------------------------------------
// "Jarvis, impara": registrazione di clic e testo scritto nelle schede
// ---------------------------------------------------------------------------
let recording = null; // { startUrl, steps: [] }

async function recordStart() {
  const tab = await activeTab();
  recording = { startUrl: tab.url || "", startTitle: tab.title || "", steps: [] };
  await chrome.storage.session.set({ recording });
  await injectRecorder(tab.id);
  return { startUrl: recording.startUrl };
}

async function recordStop() {
  if (!recording) {
    const saved = await chrome.storage.session.get("recording");
    recording = saved.recording || null;
  }
  const result = recording || { startUrl: "", steps: [] };
  recording = null;
  await chrome.storage.session.remove("recording");
  for (const tab of await chrome.tabs.query({})) {
    chrome.scripting.executeScript({ target: { tabId: tab.id }, func: () => { window.__jarvisRecorderOff && window.__jarvisRecorderOff(); } })
      .catch(() => {});
  }
  return result;
}

async function injectRecorder(tabId) {
  try {
    await chrome.scripting.executeScript({ target: { tabId, allFrames: false }, func: pageRecorder });
  } catch (e) { /* pagine di Chrome: non si registrano */ }
}

// Pagina nuova (clic su un link) durante la registrazione: si continua a registrare anche li
chrome.tabs.onUpdated.addListener(async (tabId, info) => {
  if (info.status !== "complete") return;
  if (!recording) recording = (await chrome.storage.session.get("recording")).recording || null;
  if (recording) injectRecorder(tabId);
});

chrome.runtime.onMessage.addListener((msg, sender) => {
  if (!msg || msg.jarvisStep === undefined || !recording) return;
  const step = { ...msg.jarvisStep, tab_url: sender.tab ? sender.tab.url : "" };
  const last = recording.steps[recording.steps.length - 1];
  // Scrivere nello stesso campo piu volte: resta solo il testo finale
  if (step.type === "type" && last && last.type === "type" && last.target.selector === step.target.selector) {
    recording.steps[recording.steps.length - 1] = step;
  } else {
    recording.steps.push(step);
  }
  chrome.storage.session.set({ recording });
});

async function replayInTab(func, args) {
  const tab = await activeTab();
  const [res] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func, args });
  return res ? res.result : null;
}

// ---------------------------------------------------------------------------
// Funzioni eseguite DENTRO la pagina (devono essere autosufficienti)
// ---------------------------------------------------------------------------
function pageFindResults(selectors, index) {
  const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden"; };
  let items = [];
  for (const sel of selectors) {
    try { items = [...document.querySelectorAll(sel)].filter(visible); } catch { items = []; }
    if (items.length) break;
  }
  if (!items.length) {
    // Ricerca generica: link visibili con un testo vero nella parte principale
    const root = document.querySelector("main, [role=main], #content, article") || document.body;
    items = [...root.querySelectorAll("a[href]")].filter((a) => visible(a) && (a.innerText || "").trim().length >= 12);
  }
  items = items.slice(0, 40);
  if (!items.length) return { count: 0 };
  const i = index === -1 ? items.length - 1 : index - 1;
  if (i < 0 || i >= items.length) return { count: items.length };
  document.querySelectorAll("[data-jarvis-target]").forEach((e) => e.removeAttribute("data-jarvis-target"));
  const el = items[i];
  el.setAttribute("data-jarvis-target", "1");
  const title = (el.getAttribute("title") || el.innerText || el.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim();
  return { count: items.length, title, href: el.href || null };
}

function pageFindClickable(text) {
  const norm = (s) => (s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^\w\s]/g, " ").replace(/\s+/g, " ").trim();
  const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden"; };
  const bigrams = (s) => { s = s.replace(/ /g, ""); const out = []; for (let i = 0; i < s.length - 1; i++) out.push(s.slice(i, i + 2)); return out; };
  const dice = (a, b) => {
    const A = bigrams(a), B = bigrams(b); if (!A.length || !B.length) return a === b ? 1 : 0;
    const m = new Map(); A.forEach((x) => m.set(x, (m.get(x) || 0) + 1));
    let hit = 0; B.forEach((x) => { const c = m.get(x); if (c) { hit++; m.set(x, c - 1); } });
    return (2 * hit) / (A.length + B.length);
  };
  const wanted = norm(text);
  const nodes = [...document.querySelectorAll("button, a, [role=button], [role=link], [role=tab], [role=menuitem], input[type=submit], input[type=button], label, summary")].filter(visible);
  const labelOf = (el) => norm(el.innerText || el.getAttribute("aria-label") || el.value || el.getAttribute("title") || "");
  let best = null, bestScore = 0;
  for (const el of nodes) {
    const label = labelOf(el);
    if (!label || label.length > 80) continue;
    let score = label === wanted ? 1 : (label.includes(wanted) || wanted.includes(label) && label.length > 3) ? 0.9 : dice(label, wanted);
    if (score > bestScore) { best = el; bestScore = score; }
  }
  if (!best || bestScore < 0.75) return null;
  document.querySelectorAll("[data-jarvis-target]").forEach((e) => e.removeAttribute("data-jarvis-target"));
  best.setAttribute("data-jarvis-target", "1");
  return { label: (best.innerText || best.getAttribute("aria-label") || best.value || text).replace(/\s+/g, " ").trim().slice(0, 80) };
}

function pageFindLink(text) {
  // "apri la mia prima volta in Giappone": il link (titolo di un video, articolo...) che contiene
  // quasi tutte le parole dette, tollerando una lettera sbagliata da Whisper ("Giappona")
  const norm = (s) => (s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^\w\s]/g, " ").replace(/\s+/g, " ").trim();
  const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden"; };
  const bigrams = (s) => { const out = []; for (let i = 0; i < s.length - 1; i++) out.push(s.slice(i, i + 2)); return out; };
  const dice = (a, b) => {
    const A = bigrams(a), B = bigrams(b); if (!A.length || !B.length) return a === b ? 1 : 0;
    const m = new Map(); A.forEach((x) => m.set(x, (m.get(x) || 0) + 1));
    let hit = 0; B.forEach((x) => { const c = m.get(x); if (c) { hit++; m.set(x, c - 1); } });
    return (2 * hit) / (A.length + B.length);
  };
  const words = norm(text).split(" ").filter((w) => w.length > 2);
  if (!words.length) return null;
  let best = null, bestScore = 0, bestLen = Infinity;
  for (const el of document.querySelectorAll("a[href]")) {
    if (!visible(el)) continue;
    const label = norm(el.getAttribute("title") || el.getAttribute("aria-label") || el.innerText);
    if (!label || label.length > 300) continue;
    const labelWords = label.split(" ");
    const hits = words.filter((w) => label.includes(w) || labelWords.some((lw) => lw.length > 3 && dice(lw, w) >= 0.75)).length;
    const score = hits / words.length;
    if (score > bestScore || (score === bestScore && label.length < bestLen)) { best = el; bestScore = score; bestLen = label.length; }
  }
  if (!best || bestScore < 0.75) return null;
  document.querySelectorAll("[data-jarvis-target]").forEach((e) => e.removeAttribute("data-jarvis-target"));
  best.setAttribute("data-jarvis-target", "1");
  return { label: (best.getAttribute("title") || best.innerText || "").replace(/\s+/g, " ").trim().slice(0, 120), href: best.href };
}

function pageClickMarked() {
  const el = document.querySelector("[data-jarvis-target]");
  if (!el) return false;
  el.removeAttribute("data-jarvis-target");
  el.scrollIntoView({ block: "center" });
  el.click();
  return true;
}

function pageTypeText(text) {
  const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const editable = (el) => el && (el.isContentEditable || el.tagName === "TEXTAREA" ||
    (el.tagName === "INPUT" && !["button", "submit", "checkbox", "radio", "hidden", "file", "image", "reset"].includes((el.type || "").toLowerCase())));
  let el = document.activeElement;
  if (!editable(el)) {
    const sels = ["input[type=search]", "[role=searchbox]", "[role=combobox] input", "input[name=q]", "input[name=search_query]",
      "textarea", "[contenteditable=true]", "input[type=text]", "input:not([type])"];
    el = null;
    for (const s of sels) { el = [...document.querySelectorAll(s)].find((e) => visible(e) && !e.disabled && !e.readOnly); if (el) break; }
  }
  if (!el) return { ok: false, reason: "no_field" };
  if ((el.type || "").toLowerCase() === "password") return { ok: false, reason: "password" };
  el.focus();
  if (el.isContentEditable) {
    document.execCommand("insertText", false, text);
  } else {
    // Imposta il valore come farebbe la tastiera, cosi anche i siti fatti con React se ne accorgono
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, text);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }
  return { ok: true };
}

function pagePressEnter() {
  const el = document.activeElement || document.body;
  const opts = { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true };
  const notCancelled = el.dispatchEvent(new KeyboardEvent("keydown", opts));
  el.dispatchEvent(new KeyboardEvent("keypress", opts));
  el.dispatchEvent(new KeyboardEvent("keyup", opts));
  // Se nessuno ha gestito il tasto e il campo sta in un modulo (es. una ricerca), lo si invia
  if (notCancelled && el.form) {
    if (el.form.querySelector("input[type=password]")) return { submitted: false, reason: "password_form" };
    el.form.requestSubmit ? el.form.requestSubmit() : el.form.submit();
    return { submitted: true };
  }
  return { submitted: false };
}

function pageSubmitForm() {
  // Seconda prova di "invio": il sito ha intercettato il tasto ma non ha cambiato pagina
  const el = document.activeElement;
  const form = el && (el.form || el.closest("form"));
  if (!form) return { submitted: false };
  if (form.querySelector("input[type=password]")) return { submitted: false, reason: "password_form" };
  form.requestSubmit ? form.requestSubmit() : form.submit();
  return { submitted: true };
}

function pageScroll(dy) { window.scrollBy({ top: dy, behavior: "smooth" }); return true; }

function pageRead(what) {
  if (what === "title") return document.title;
  // In ordine di preferenza: testo dell'articolo (Wikipedia, giornali), poi il contenuto principale
  // (uno alla volta: querySelector con la virgola prenderebbe il primo nell'ordine della pagina)
  const m = ["#mw-content-text", "article", "[role=main]", "main", "#content"]
    .map((s) => document.querySelector(s)).find(Boolean) || document.body;
  const ps = [...m.querySelectorAll("p")].map((p) => p.innerText.replace(/\s+/g, " ").trim()).filter((t) => t.length > 60);
  const t = ps.length ? ps.slice(0, 3).join(" ") : (m.innerText || "");
  return t.replace(/\s+/g, " ").replace(/\[\d+\]/g, "").trim().slice(0, 600);
}

function pageMediaToggle(mode) {
  const v = [...document.querySelectorAll("video")].find((v) => v.offsetWidth > 0);
  if (!v) return null;
  const play = mode === "play" || (mode === "toggle" && v.paused);
  if (play) { v.play(); return "play"; }
  v.pause();
  return "pause";
}

function pageVideoVolume(delta, set) {
  const clamp = (n) => Math.max(0, Math.min(100, Math.round(n)));
  const yt = document.getElementById("movie_player");
  if (yt && typeof yt.getVolume === "function" && typeof yt.setVolume === "function") {
    const before = yt.isMuted && yt.isMuted() ? 0 : yt.getVolume();
    const after = clamp(set !== null ? set : before + delta);
    if (yt.unMute && after > 0) yt.unMute();
    yt.setVolume(after);
    return { before, volume: after, playing: yt.getPlayerState ? yt.getPlayerState() === 1 : true };
  }
  const v = [...document.querySelectorAll("video, audio")].find((m) => !m.paused) ||
            [...document.querySelectorAll("video")].find((m) => m.offsetWidth > 0);
  if (!v) return null;
  const before = v.muted ? 0 : Math.round(v.volume * 100);
  const after = clamp(set !== null ? set : before + delta);
  v.muted = after === 0 ? v.muted : false;
  v.volume = after / 100;
  return { before, volume: after, playing: !v.paused };
}

// Registratore: per ogni clic salva testo visibile, aria-label, ruolo e un selettore CSS di riserva.
// Non registra MAI i campi password (ne il loro contenuto, ne il fatto che li hai cliccati).
function pageRecorder() {
  if (window.__jarvisRecorderOn) return;
  window.__jarvisRecorderOn = true;
  const isSecret = (el) => {
    if (!el || !el.closest) return false;
    const input = el.closest("input");
    const ac = (input && input.getAttribute("autocomplete")) || "";
    return !!(input && (input.type === "password" || /password|cc-|one-time-code/.test(ac)));
  };
  const cssPath = (el) => {
    if (el.id && /^[A-Za-z][\w-]*$/.test(el.id)) return "#" + el.id;
    const parts = [];
    for (let n = el; n && n.nodeType === 1 && parts.length < 5; n = n.parentElement) {
      let part = n.tagName.toLowerCase();
      const parent = n.parentElement;
      if (parent) {
        const same = [...parent.children].filter((c) => c.tagName === n.tagName);
        if (same.length > 1) part += `:nth-of-type(${same.indexOf(n) + 1})`;
      }
      parts.unshift(part);
      if (n.id && /^[A-Za-z][\w-]*$/.test(n.id)) { parts[0] = "#" + n.id; break; }
    }
    return parts.join(" > ");
  };
  const clickable = (el) => el.closest("a, button, [role=button], [role=link], [role=menuitem], [role=tab], [role=option], " +
                                       "input[type=submit], input[type=button], input[type=checkbox], input[type=radio], summary, label") || el;
  const describe = (el) => ({
    text: (el.innerText || el.value || "").replace(/\s+/g, " ").trim().slice(0, 80),
    aria: (el.getAttribute("aria-label") || el.getAttribute("title") || "").trim().slice(0, 80),
    role: el.getAttribute("role") || el.tagName.toLowerCase(),
    placeholder: (el.getAttribute("placeholder") || "").slice(0, 60),
    name: (el.getAttribute("name") || "").slice(0, 60),
    selector: cssPath(el),
  });
  const send = (step) => { try { chrome.runtime.sendMessage({ jarvisStep: { ...step, t: Date.now(), url: location.href } }); } catch (e) {} };

  const onClick = (e) => {
    if (!e.isTrusted || isSecret(e.target)) return;
    const el = clickable(e.target);
    send({ type: "click", target: describe(el) });
  };
  const onChange = (e) => {
    const el = e.target;
    if (!e.isTrusted || isSecret(el) || !(el.matches && el.matches("input, textarea, [contenteditable=true]"))) return;
    if (el.type && /checkbox|radio|submit|button|file/.test(el.type)) return;
    const text = el.isContentEditable ? el.innerText : el.value;
    send({ type: "type", target: describe(el), text: String(text || "").slice(0, 500) });
  };
  const onKey = (e) => {
    if (!e.isTrusted || e.key !== "Enter" || isSecret(e.target)) return;
    if (e.target.matches && e.target.matches("input, textarea, [contenteditable=true]")) {
      onChange({ target: e.target, isTrusted: true });
      send({ type: "key", key: "enter" });
    }
  };
  document.addEventListener("click", onClick, true);
  document.addEventListener("change", onChange, true);
  document.addEventListener("keydown", onKey, true);
  window.__jarvisRecorderOff = () => {
    document.removeEventListener("click", onClick, true);
    document.removeEventListener("change", onChange, true);
    document.removeEventListener("keydown", onKey, true);
    window.__jarvisRecorderOn = false;
  };
}

// Ripetizione: cerca l'elemento per aria-label, poi per testo visibile, poi col selettore di riserva.
async function pageReplayClick(target, timeoutMs) {
  // (copiata qui: le funzioni iniettate nella pagina devono essere autosufficienti)
  async function pageReplayFind(target, timeoutMs) {
    const norm = (s) => (s || "").replace(/\s+/g, " ").trim().toLowerCase();
    const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden"; };
    const find = () => {
      const pool = [...document.querySelectorAll("a, button, [role], input, textarea, select, summary, label, [contenteditable=true], [aria-label], [title]")].filter(visible);
      if (target.aria) {
        const a = pool.find((el) => norm(el.getAttribute("aria-label") || el.getAttribute("title")) === norm(target.aria));
        if (a) return a;
      }
      if (target.text) {
        const exact = pool.find((el) => norm(el.innerText || el.value) === norm(target.text));
        if (exact) return exact;
      }
      if (target.placeholder) {
        const p = pool.find((el) => norm(el.getAttribute("placeholder")) === norm(target.placeholder));
        if (p) return p;
      }
      if (target.name) {
        const n = document.querySelector(`[name="${CSS.escape(target.name)}"]`);
        if (n && visible(n)) return n;
      }
      if (target.selector) {
        try { const s = document.querySelector(target.selector); if (s && visible(s)) return s; } catch (e) {}
      }
      if (target.text && target.text.length > 3) {
        return pool.find((el) => norm(el.innerText).startsWith(norm(target.text))) || null;
      }
      return null;
    };
    const end = Date.now() + timeoutMs;
    while (Date.now() < end) {
      const el = find();
      if (el) return el;
      await new Promise((r) => setTimeout(r, 300));
    }
    return null;
  }
  const el = await pageReplayFind(target, timeoutMs);
  if (!el) return { ok: false };
  el.scrollIntoView({ block: "center" });
  el.click();
  return { ok: true };
}

async function pageReplayType(target, text, timeoutMs) {
  // (copiata qui: le funzioni iniettate nella pagina devono essere autosufficienti)
  async function pageReplayFind(target, timeoutMs) {
    const norm = (s) => (s || "").replace(/\s+/g, " ").trim().toLowerCase();
    const visible = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden"; };
    const find = () => {
      const pool = [...document.querySelectorAll("a, button, [role], input, textarea, select, summary, label, [contenteditable=true], [aria-label], [title]")].filter(visible);
      if (target.aria) {
        const a = pool.find((el) => norm(el.getAttribute("aria-label") || el.getAttribute("title")) === norm(target.aria));
        if (a) return a;
      }
      if (target.text) {
        const exact = pool.find((el) => norm(el.innerText || el.value) === norm(target.text));
        if (exact) return exact;
      }
      if (target.placeholder) {
        const p = pool.find((el) => norm(el.getAttribute("placeholder")) === norm(target.placeholder));
        if (p) return p;
      }
      if (target.name) {
        const n = document.querySelector(`[name="${CSS.escape(target.name)}"]`);
        if (n && visible(n)) return n;
      }
      if (target.selector) {
        try { const s = document.querySelector(target.selector); if (s && visible(s)) return s; } catch (e) {}
      }
      if (target.text && target.text.length > 3) {
        return pool.find((el) => norm(el.innerText).startsWith(norm(target.text))) || null;
      }
      return null;
    };
    const end = Date.now() + timeoutMs;
    while (Date.now() < end) {
      const el = find();
      if (el) return el;
      await new Promise((r) => setTimeout(r, 300));
    }
    return null;
  }
  const el = await pageReplayFind(target, timeoutMs);
  if (!el) return { ok: false };
  if (el.type === "password") return { ok: false, error: "password" };
  el.focus();
  if (el.isContentEditable) {
    document.execCommand("selectAll", false, null);
    document.execCommand("insertText", false, text);
  } else {
    const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value");
    if (setter && setter.set) setter.set.call(el, text); else el.value = text;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }
  return { ok: true };
}

function pageCheckBlocked() {
  const frames = ["recaptcha", "hcaptcha", "challenges.cloudflare.com", "arkoselabs", "funcaptcha"];
  for (const f of document.querySelectorAll("iframe")) {
    const r = f.getBoundingClientRect();
    if (frames.some((x) => (f.src || "").includes(x)) && r.height > 30 && r.width > 30) return true;
  }
  if (location.pathname.startsWith("/sorry/")) return true;
  const text = (document.body ? document.body.innerText : "").slice(0, 3000);
  return /non sono un robot|i'?m not a robot|verifica di essere (un )?uman|verify you are human|traffico insolito|unusual traffic|are you a robot|checking your browser/i.test(text);
}

function pageRejectConsent() {
  // Solo pulsanti con questo testo esatto: la scelta piu riservata sui cookie
  const re = /^\s*(rifiuta tutto|rifiuta tutti|rifiuta i cookie|rifiuta cookie non necessari|reject all|reject all cookies|solo necessari|solo cookie necessari|only necessary|necessary only|decline all)\s*$/i;
  const btn = [...document.querySelectorAll("button, [role=button], tp-yt-paper-button")]
    .find((b) => { const r = b.getBoundingClientRect(); return r.width > 0 && re.test(b.innerText || b.getAttribute("aria-label") || ""); });
  if (!btn) return false;
  btn.click();
  return true;
}
