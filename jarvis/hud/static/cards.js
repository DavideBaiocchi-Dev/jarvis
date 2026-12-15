// Schede olografiche: una funzione per tipo di dato. Il testo che arriva da fuori (mail, Discord,
// notizie) viene sempre "escapato": e solo testo, mai HTML.

export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

const num = (v, digits = 0) => (typeof v === "number" && isFinite(v) ? v.toFixed(digits).replace(".", ",") : "--");
const pct = (v) => Math.max(0, Math.min(100, Number(v) || 0));
const bar = (v, hotAt = 85) => `<div class="bar${pct(v) >= hotAt ? " hot" : ""}"><i style="--w:${pct(v)}%" data-w="${pct(v)}"></i></div>`;

const WEATHER_ICON = (code) => {
  if (code === 0) return "☀";
  if (code <= 3) return "⛅";
  if (code <= 48) return "🌫";
  if (code <= 67 || (code >= 80 && code <= 82)) return "🌧";
  if (code <= 77 || code === 85 || code === 86) return "❄";
  return "⛈";
};

const RENDER = {
  weather(d) {
    const days = (d.days || []).map((x, i) => `
      <div class="cell"><span>${["Oggi", "Domani", "Dopodomani"][i] || ""}</span>
        <b>${WEATHER_ICON(x.code)} ${num(x.max)}° / ${num(x.min)}°</b><span>${x.rain ? esc(x.rain) + "% pioggia" : "niente pioggia"}</span></div>`).join("");
    return `<h3>Meteo · ${esc(d.city)}</h3>
      <div class="row"><span class="big">${num(d.temp)}°</span><span>${WEATHER_ICON(d.code)} ${esc(d.desc)}</span>
      <span class="muted">percepita ${num(d.feels)}° · vento ${num(d.wind)} km/h</span></div>
      <div class="cols">${days}</div>`;
  },
  news(d) {
    const items = (d.items || []).slice(0, 5).map((t) => `<li>${esc(t)}</li>`).join("");
    return `<h3>Notizie${d.topic ? " · " + esc(d.topic) : ""}</h3><ul>${items}</ul>`;
  },
  system(d) {
    const cells = [];
    if (d.cpu !== undefined) cells.push(`<div class="cell"><span>CPU</span><b>${num(d.cpu)}%</b>${bar(d.cpu)}</div>`);
    if (d.ram !== undefined) cells.push(`<div class="cell"><span>RAM</span><b>${num(d.ram)}%</b>${bar(d.ram)}</div>`);
    if (d.gpu) {
      cells.push(`<div class="cell"><span>GPU</span><b>${num(d.gpu.util)}%</b>${bar(d.gpu.util)}</div>`);
      cells.push(`<div class="cell"><span>GPU °C</span><b>${num(d.gpu.temp)}°</b>${bar(d.gpu.temp, 80)}</div>`);
    }
    if (d.disk_free !== undefined) {
      const used = d.disk_total ? 100 - (d.disk_free / d.disk_total) * 100 : 0;
      cells.push(`<div class="cell"><span>Disco C</span><b>${num(d.disk_free)} GB liberi</b>${bar(used, 90)}</div>`);
    }
    if (d.vram) cells.push(`<div class="cell"><span>VRAM</span><b>${esc(d.vram)}</b></div>`);
    return `<h3>Sistema</h3><div class="cols">${cells.join("")}</div>`;
  },
  timer(d) {
    const label = { timer: "Timer", reminder: "Promemoria", alarm: "Sveglia" }[d.timer_kind] || "Timer";
    return `<h3>${label}</h3><div class="row"><span class="big" data-countdown="${Number(d.due) || 0}">--:--</span>
      <span>${esc(d.text || "")}</span></div>`;
  },
  speedtest(d) {
    return `<h3>Speed test${d.server ? " · " + esc(d.server) : ""}</h3>
      <div class="cols">
        <div class="cell"><span>Download</span><b>${num(d.download, 1)} Mbps</b></div>
        <div class="cell"><span>Upload</span><b>${num(d.upload, 1)} Mbps</b></div>
        <div class="cell"><span>Ping</span><b>${num(d.ping)} ms</b></div>
        ${d.jitter !== undefined ? `<div class="cell"><span>Jitter</span><b>${num(d.jitter, 1)} ms</b></div>` : ""}
      </div>`;
  },
  network(d) {
    const rows = (d.checks || []).map((c) => `<li>${c.ok ? "✔" : "✖"} ${esc(c.label)}${c.detail ? ` <span class="muted">${esc(c.detail)}</span>` : ""}</li>`).join("");
    return `<h3>Diagnosi rete</h3><ul>${rows}</ul>${d.verdict ? `<p>${esc(d.verdict)}</p>` : ""}`;
  },
  mail(d) {
    const items = (d.items || []).slice(0, 6).map((m) =>
      `<li><b>${esc(m.from)}</b> — ${esc(m.subject)}${m.important ? " ★" : ""}</li>`).join("");
    return `<h3>Posta${d.title ? " · " + esc(d.title) : ""}</h3>${items ? `<ul>${items}</ul>` : `<p class="muted">Nessuna mail.</p>`}`;
  },
  discord(d) {
    const list = (title, xs) => (xs && xs.length ? `<p class="muted">${title}</p><ul>${xs.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "");
    return `<h3>Discord · ${esc(d.channel || "")}</h3>${list("Argomenti", d.topics)}${list("Importante", d.important)}${list("Per te", d.questions)}`;
  },
  claude(d) {
    return `<h3>Claude${d.project ? " · " + esc(d.project) : ""}</h3><p>${esc(d.summary || "")}</p>
      ${d.files && d.files.length ? `<p class="muted">File modificati</p><ul>${d.files.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>` : ""}`;
  },
  screen(d) {
    return `<h3>Schermo</h3><p>${esc(d.text || "")}</p>`;
  },
  text(d) {
    return `<h3>${esc(d.title || "Jarvis")}</h3>${(d.lines || []).map((l) => `<p>${esc(l)}</p>`).join("")}`;
  },
};

export function renderCard(kind, data) {
  const fn = RENDER[kind] || RENDER.text;
  const el = document.createElement("div");
  el.className = `card card-${kind}`;
  el.innerHTML = fn(data || {});
  // Le barre si riempiono con un attimo di ritardo: animazione di "caricamento"
  requestAnimationFrame(() => setTimeout(() => {
    el.querySelectorAll(".bar > i").forEach((i) => { i.style.width = i.dataset.w + "%"; });
  }, 60));
  return el;
}

export function tickCountdowns(root) {
  const now = Date.now() / 1000;
  root.querySelectorAll("[data-countdown]").forEach((el) => {
    const left = Math.max(0, Math.round(Number(el.dataset.countdown) - now));
    const h = Math.floor(left / 3600), m = Math.floor((left % 3600) / 60), s = left % 60;
    el.textContent = (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s).padStart(2, "0");
  });
}
