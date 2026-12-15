// Opzioni dell'estensione: per ora solo la porta su cui ascolta Jarvis.
const DEFAULT_PORT = 47115;
const input = document.getElementById("port");
const status = document.getElementById("status");

chrome.storage.local.get({ port: DEFAULT_PORT }).then(({ port }) => { input.value = port; });

document.getElementById("save").addEventListener("click", async () => {
  const port = Number(input.value);
  if (!Number.isInteger(port) || port < 1024 || port > 65535) {
    status.style.color = "#c33";
    status.textContent = "Porta non valida (1024-65535)";
    return;
  }
  await chrome.storage.local.set({ port });
  status.style.color = "";
  status.textContent = "Salvato";
  setTimeout(() => { status.textContent = ""; }, 2000);
});
