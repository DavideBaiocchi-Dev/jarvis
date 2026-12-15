# Jarvis — assistente vocale per Windows

Prototipo di assistente vocale (riconoscimento vocale tutto in locale): ascolta il microfono,
trascrive con Whisper (sulla GPU se c'è), reagisce solo alle frasi che iniziano
con **"Jarvis"**, apre programmi e siti, spegne o riavvia il PC (con conferma) e
risponde a voce.

Esempi:

- "Jarvis, apri Discord" / "Jarvis, avvia Rainbow Six Siege"
- "Jarvis, apri YouTube" / "Jarvis, apri repubblica.it"
- "Jarvis, apri link" → apre in Chrome il link che hai copiato (Ctrl+C); solo indirizzi web, mai file o programmi
- "Jarvis, spegni il PC" → "Vuoi davvero spegnere il PC?" → "Sì"
- "Jarvis, annulla spegnimento"
- "Jarvis" → "Dimmi." → "apri Spotify"
- "Jarvis, chiudi Discord" / "termina Spotify" / "spegni Steam"
- "Jarvis, esci"
- "Ciao Jarvis" → "Buonasera, signore. Come sta oggi?" → "bene" (senza ridire "Jarvis")
- "Jarvis, che ore sono?" / "che giorno è?" / "raccontami una barzelletta"

## Navigazione web (nel tuo Chrome)

Jarvis comanda il **tuo** Chrome, con le tue schede e i tuoi login, tramite l'estensione
in `chrome-extension/`. L'estensione parla solo con Jarvis sul tuo PC (127.0.0.1) e accetta
comandi solo da lui.

**Installazione (una volta):**

1. In Chrome apri `chrome://extensions`
2. Attiva **Modalità sviluppatore** (in alto a destra)
3. **Carica estensione non pacchettizzata** → scegli la cartella `jarvis-voice\chrome-extension`
4. Fissa l'icona di Jarvis nella barra delle estensioni: se mostra "off", Jarvis non è acceso

L'estensione ha un ID fisso (`agbddgbpamobknlpmehiihcdcmbnkicp`, dalla `key` nel `manifest.json`) e Jarvis
accetta collegamenti **solo** da quell'ID: le altre estensioni installate in Chrome non possono parlargli.
Se usi un'estensione diversa, aggiungi il suo ID in `config.json → browser.extension_ids`.
Se cambi `browser.bridge_port`, metti la stessa porta nelle **Opzioni** dell'estensione
(tasto destro sull'icona → Opzioni).

> Aggiornando dalla versione 1.2: in `chrome://extensions` rimuovi la vecchia estensione Jarvis e
> ricaricala dalla cartella `chrome-extension` (l'ID è cambiato, quella vecchia non viene più accettata).

Se modifichi i file dell'estensione, premi il pulsante ricarica ↻ sulla sua scheda in `chrome://extensions`.

**Cosa puoi dire:**

- "apri YouTube, cerca lofi e apri il primo video" (più comandi in una frase: virgole, "poi", "e" + verbo)
- "cerca su YouTube …", "cerca … su Amazon", "cerca …" (sul sito aperto, altrimenti Google)
- "apri il primo / secondo / ultimo video / risultato"
- "clicca su Iscriviti", "scrivi ciao a tutti", "premi invio"
- "scorri giù / su", "torna indietro", "vai avanti", "ricarica"
- "metti in pausa", "riprendi"
- "leggimi il titolo", "leggi" (le prime frasi della pagina)
- "nuova scheda", "chiudi questa scheda", "chiudi YouTube" (chiude le schede di quel sito)

**Regole di sicurezza:**

- clic su "Acquista", "Paga", "Invia", "Ordina"… e invio nelle pagine di pagamento: Jarvis chiede conferma a voce;
- non scrive mai nei campi password e non invia moduli con password;
- captcha e controlli antibot: avvisa ("Risolvilo tu, io aspetto"), aspetta fino a 3 minuti, non li tocca mai;
- avvisi dei cookie: sceglie da solo "Rifiuta tutto" quando c'è quel pulsante.

Senza estensione, aprire siti e cercare funziona comunque (si apre il link nel browser
predefinito); le azioni dentro la pagina invece la richiedono. Alternativa senza estensione:
`browser.mode` a `"playwright"` usa un Chrome separato con un profilo di Jarvis (login da rifare).
Per spegnere tutta la navigazione: `modules.browser_control` a `false`.

## Cervello AI (locale, gratis)

Con [Ollama](https://ollama.com) installato e il modello scaricato (`ollama pull qwen3:8b`, circa 5 GB),
Jarvis capisce anche le frasi che le regole non prevedono:

- "metti un po' di musica tranquilla" → cerca su YouTube e apre il primo video
- "non sento niente, alza un po'" → alza il volume
- "devo parlare con mia madre, mutami su Discord" → muta il microfono
- "che tempo farà nel weekend a Napoli?" → meteo di domani e dopodomani
- domande e chiacchiere: "quanto è alto l'Everest?", "che mi consigli stasera?"

Come funziona: le frasi che Jarvis conosce restano istantanee; solo le altre vanno all'AI, che le
traduce in comandi di Jarvis (circa mezzo secondo). Le conferme restano tutte (Discord, acquisti,
spegnimento). Ricorda le ultime frasi per qualche minuto ("e domani?").

Il modello usa circa 5 GB della scheda video e si libera dopo 15 minuti senza frasi libere
(`interpreter.ai.keep_alive`). Per i giochi pesanti puoi spegnerlo dal pannello (**Cervello AI**).

## Modalità conversazione

Dopo il primo "Jarvis" non serve ripeterlo: Jarvis resta in ascolto per **30 secondi**, e la
finestra riparte dopo ogni sua risposta e ogni tua frase.

- "Jarvis" → "Dimmi." → "che tempo fa?" → "e domani?" → "metti un po' di musica" → "basta"
- Esce con **"basta"**, **"a posto così"**, **"grazie è tutto"** (e simili) o col silenzio a fine finestra.
- Nella conversazione ignora rumori, frasi senza senso e le "allucinazioni" di Whisper ("Sottotitoli a cura di…"):
  se non capisce resta zitto e non apre niente. Ignora anche le voci molto più basse della tua (TV, persone
  in chiamata), confrontandole col volume del tuo "Jarvis".
- **Modalità gioco / chiamata**: finestra più corta (10 s), da pannello o a voce ("modalità gioco").
- L'icona vicino all'orologio diventa **verde** mentre la conversazione è attiva.
- Durata, modalità gioco e on/off: pannello → *Conversazione*, oppure `config.json → conversation`.

## Conferme configurabili

`config.json → confirmations` (o pannello → *Conferme*, o a voce "togli la conferma per Discord"):

| Chiave | Cosa | Di serie |
|---|---|---|
| `discord_send` | inviare un messaggio su Discord | no |
| `type_in_app_send` | premere invio dopo "scrivi su <app>: …" | no |
| `email_send` | inviare una mail | sì |
| `shutdown_restart` | spegnere o riavviare | sì |
| `sleep` | sospensione | sì |
| `empty_bin` | svuotare il cestino | sì |
| `browser_purchase` | acquisti, pagamenti e invii nel browser | sì |

Con la conferma spenta Jarvis esegue e dice solo l'esito. Restano **sempre** attivi i controlli di
sicurezza: prima di inviare un messaggio verifica dal titolo della finestra di essere nella chat
giusta (se no chiede), e il cervello AI non può saltare una conferma attiva (la conferma la dai solo
tu, a voce). Commit e push di Claude chiedono sempre conferma.

## Volume intelligente

- "alza il volume" alza quello di Windows (ora letto e impostato con precisione dal mixer). Se è già
  al 100% e in Chrome sta suonando un video, alza **il volume del video** (anche il lettore di
  YouTube, la cui barra resta allineata). Lo stesso con "abbassa" quando è a zero.
- Volume della singola app, come nel mixer di Windows: "alza il volume di YouTube", "abbassa Discord",
  "metti Spotify al 30", "muta Discord", "smuta Discord". Le app si riconoscono dai programmi e dai
  siti in `config.json` (i siti suonano dentro Chrome).

Serve `pycaw` (in `requirements.lock`). Senza, Jarvis usa i tasti del volume come prima.

## Interfaccia 3D (HUD)

Una sfera/reattore in stile film, in sovrimpressione sullo schermo (cartella `jarvis/hud/`):

- **finestra trasparente**, sempre davanti, che **non prende i clic** e non compare nella barra;
- si **accende** quando dici "Jarvis", **pulsa** mentre ascolta, **ruota con anelli e particelle**
  mentre pensa, **vibra a ritmo della voce** mentre parla, si **dissolve** a fine conversazione;
- intorno: **CPU, GPU (uso e temperatura), RAM, ora e meteo** (la tua città dal pannello);
- sotto: quello che hai detto e la risposta, che svaniscono dopo qualche secondo;
- **schede olografiche** per meteo, mail, speed test, info sistema, timer, resoconto Discord,
  notizie, risposte di Claude: compaiono con un'animazione e svaniscono;
- **sequenza di avvio**: la sfera si accende, i widget si caricano e Jarvis dice
  "Sistemi online. Buonasera, signore." (saluto in base all'ora). Disattivabile;
- niente effetti sonori;
- si **nasconde da sola** con giochi o video a schermo intero; disegno limitato a 30 fotogrammi e
  fermo del tutto quando è nascosta.

Posizione (9 posti), dimensione, trasparenza, widget, schede, scritte e avvio animato si cambiano dal
pannello → *Interfaccia 3D* o a voce: "sposta la sfera in alto a destra", "ingrandisci la sfera",
"nascondi i widget", "disattiva l'avvio animato", "spegni la sfera" / "accendi la sfera".

Come funziona: è una pagina WebGL (Three.js, incluso nella repo) in una finestra di **pywebview**
con il motore Edge WebView2 di Windows 10/11, avviata come processo a parte (se si chiude, Jarvis
continua). Il nero è il colore trasparente, quindi i bagliori sfumano verso il nero. Gli eventi
arrivano dal pannello locale (solo 127.0.0.1 e solo col token: un sito non può leggere cosa dici).
L'HUD parte con l'avvio in background (icona), non con `main.py` da console.

## Pannello di controllo

Doppio clic sull'icona: pannello in stile fantascienza coerente con l'HUD, con la sfera animata in
alto che segue lo stato di Jarvis. Sezioni: voce, **conversazione**, **conferme**, **interfaccia 3D**,
microfono, i tuoi dati, moduli, ultimi comandi. Tutto si salva in `data/settings.json` e vale subito.

**Ogni impostazione si cambia anche a voce**, e Jarvis dice cosa ha cambiato:

| Frase | Cosa cambia |
|---|---|
| "metti la voce William" | voce |
| "parla più lento" / "parla più veloce" | velocità |
| "voce più grave" / "più acuta", "parla più forte" | tono, volume della voce |
| "spegni il cervello AI" / "accendi il cervello" | cervello AI |
| "togli la conferma per Discord", "metti la conferma per le mail" | conferme |
| "sposta la sfera in alto a destra", "ingrandisci la sfera" | posizione e dimensione dell'HUD |
| "nascondi i widget", "mostra le schede", "togli le scritte" | parti dell'HUD |
| "disattiva l'avvio animato" | sequenza di avvio |
| "modalità gioco", "togli la modalità gioco", "ascoltami per 60 secondi" | conversazione |
| "spegni la navigazione" | navigazione web |

## Jarvis vede lo schermo

- "cosa c'è sullo schermo?", "leggimi questo errore", "spiegami questa finestra", "cosa dice qui?"
- Fa uno screenshot (tutto lo schermo, o la finestra attiva per "questa finestra" e "cosa dice qui")
  e lo passa a un modello con la vista **in locale con Ollama**: `ollama pull qwen2.5vl:7b`
  (`config.json → vision.model`). L'immagine resta in memoria, non va su internet.
- Per gli errori dice anche la soluzione. Risponde in 2-3 frasi e mostra la scheda nell'HUD.
- "chiedi a Claude cosa c'è sullo schermo" (o se il modello locale non c'è, dopo il tuo sì) lo passa
  a Claude Code: lo screenshot si salva in `data/tmp/` solo il tempo necessario e si cancella appena
  Claude ha finito.

## Diagnosi di internet e speed test

- **Speed test**: "fai uno speed test", "speed test", "quanto va internet". Usa la CLI ufficiale di
  Ookla (`speedtest.exe`, licenza accettata in automatico): se manca, la prima volta la scarica in
  `data/tools/`. Dice download, upload e ping e mostra la scheda.
- **Diagnosi**: "ho problemi con internet", "analizza la rete", "internet va lento",
  "controlla la connessione". Controlla, con comandi di sola lettura e timeout brevi: scheda di rete
  e cavo/Wi-Fi (`Get-NetAdapter`), IP e gateway (`ipconfig`), ping al router, poi a 1.1.1.1 e 8.8.8.8,
  DNS (`nslookup`), e infine lo speed test. Spiega in 2-3 frasi dove sta il problema e cosa fare.
- Le azioni che cambiano qualcosa (svuotare la cache DNS, riavviare la scheda di rete) le propone e
  le fa **solo col tuo sì**. Riavviare la scheda richiede Jarvis avviato come amministratore.

## Modalità analisi

"perché il PC è lento?", "analizza il PC", "perché mi crasha il gioco?", "cosa non va nel computer":
il cervello AI sceglie fino a 6 controlli da una **lista fissa di comandi di sola lettura** —
`systeminfo`, processi per CPU e RAM, carico del processore, RAM, dischi e loro salute, temperature,
errori di Windows delle ultime 24 ore, programmi all'avvio, `ipconfig`, `Get-NetAdapter`, `ping`,
`nslookup`, speed test — Jarvis li esegue, l'AI legge l'output e risponde a voce con la causa
probabile e cosa fare.

Sicurezza: l'AI sceglie solo il *nome* di un controllo; il comando vero lo scrive Jarvis. Un
controllo fuori lista non viene mai eseguito (finisce nel registro), niente comandi distruttivi,
niente shell, output troncato. Senza cervello AI usa controlli predefiniti e un riassunto semplice.

## Impara guardandomi

1. "Jarvis, impara" → Jarvis ti guarda.
2. Fai la procedura: clic e testo nel browser, clic e scorciatoie nelle app (Discord, Blocco note…).
3. "Jarvis, fatto, chiamala *apri la posta di lavoro*" → salvata in `data/routines.json`.
4. "Jarvis, fai apri la posta di lavoro" → la ripete.

- Nel **browser** registra l'estensione (versione 1.4: ricaricala in `chrome://extensions`): per ogni
  clic il testo visibile, l'aria-label, il ruolo e un selettore CSS di riserva, più il sito di partenza.
- Nelle **app desktop** UI Automation salva nome, tipo di controllo e finestra dell'elemento sotto il
  mouse (non le coordinate, così funziona anche se la finestra si sposta) e le scorciatoie da tastiera.
  Non registra quello che scrivi nelle app.
- **Mai** i campi password: né il contenuto, né i clic.
- Ripetendo, cerca ogni elemento per nome; se non lo trova **si ferma e dice quale**.
- Anche: "che procedure conosci", "cancella la procedura <nome>", "annulla la registrazione".
  Il cervello AI conosce le procedure ("fammi quella cosa della posta").

## Resoconto dei canali Discord

"Jarvis, fammi il resoconto del canale generale", con "di oggi", "delle ultime 2 ore",
"degli ultimi 50". Risponde in breve, a voce e in una scheda: argomenti, cose importanti e chi le
ha dette, domande rivolte a te (`discord.my_names`: i tuoi nomi su Discord).

**Col bot (consigliato)**, nei server dove c'è il tuo bot (es. MATRIX-B0T):

1. [Discord Developer Portal](https://discord.com/developers/applications) → il tuo bot → *Bot* →
   attiva **Message Content Intent**.
2. Copia il token e mettilo nella variabile d'ambiente `JARVIS_DISCORD_BOT_TOKEN` (mai in config.json):
   ```powershell
   setx JARVIS_DISCORD_BOT_TOKEN "il-token-del-bot"
   ```
   poi riavvia Jarvis.
3. In `config.local.json → discord.bot.guilds` metti gli ID dei server (tasto destro sul server →
   *Copia ID server*, con la modalità sviluppatore di Discord attiva). Facoltativo:
   `discord.bot.channels` con `"nome": "ID"` per i canali più usati.

**Senza bot** (chat private, server senza il tuo bot): apre il canale con Ctrl+K e legge i messaggi
dall'app con UI Automation, scorrendo verso l'alto fino a `discord.read_scroll_pages` pagine.

## Gmail

"guardami le mail", "mi è arrivato qualcosa da Marco?", "leggimi l'ultima mail di Amazon",
"riassumimi le mail di oggi", "ci sono mail importanti?", "rispondi dicendo che arrivo alle 9",
"scrivi una mail a Marco: ci vediamo domani".

Jarvis scrive solo le parole che hai detto, te le legge e invia **solo col tuo sì** (conferma
`email_send`). Gli indirizzi: scritti per intero, dai contatti in `config.local.json → email.contacts`
(`"mamma": "mamma@example.com"`), o cercati nelle mail che vi siete scambiati.

**Collegare Gmail (una volta):**

1. Vai su [console.cloud.google.com](https://console.cloud.google.com/) e crea un progetto (es. "Jarvis").
2. *API e servizi → Libreria* → cerca **Gmail API** → **Abilita**.
3. *API e servizi → Schermata consenso OAuth*: tipo **Esterno**, nome app "Jarvis", la tua mail come
   assistenza e contatto. In **Utenti di test** aggiungi il tuo indirizzo Gmail. Salva.
4. *API e servizi → Credenziali → Crea credenziali → ID client OAuth* → tipo **App desktop** → Crea.
5. **Scarica JSON** e salvalo come `data\google_credentials.json` nella cartella di Jarvis.
6. Primo accesso, da PowerShell nella cartella di Jarvis:
   ```powershell
   .\.venv\Scripts\python.exe -m jarvis.actions.email --login
   ```
   Si apre il browser: scegli il tuo account, conferma (l'app non è verificata da Google perché è
   tua: *Avanzate → Vai a Jarvis*). Il token finisce in `data\google_token.json`.

Credenziali e token restano in `data/`, che non va su GitHub. Permessi chiesti: leggere e inviare
mail (niente cancellazione).

## Jarvis fa lavorare Claude

Jarvis usa **Claude Code** installato sul PC in modalità non interattiva (`claude -p`), col tuo
abbonamento: niente API a pagamento.

- "chiedi a Claude come funziona un'API REST", "di' a Claude di …", "fai fare a Claude …"
- "… nel progetto jarvis": lavora nella cartella di `config.local.json → claude.projects`
  (`"jarvis": "C:\\Users\\te\\jarvis-voice"`).
- Gira **in background**: Jarvis risponde subito, ti avvisa quando Claude ha finito e riassume a voce
  (scheda nell'HUD). "leggimi tutto" per la risposta completa.
- Lavori sul codice: alla fine dice **quali file ha modificato**. Claude può leggere e modificare i
  file del progetto ma **non può fare push** né cancellare; "Jarvis, fai il push" → ti chiede conferma
  → Claude fa commit e push.
- "Claude ha finito?", "ferma Claude".
- Le cose semplici (mail, meteo, PC, volume, speed test) Jarvis le fa da solo anche se dici
  "chiedi a Claude", per non consumare i tuoi limiti.

Installazione: installa Claude Code e fai l'accesso una volta da terminale con `claude`. Se il
comando non è nel PATH, scrivi il percorso completo in `config.json → claude.command`.

## Abilità

Oltre ad aprire e chiudere, Jarvis ha decine di abilità (cartella `jarvis/skills/`), ognuna
con tanti modi di dirla. Il pannello mostra quante sono.

| Tema | Esempi |
|---|---|
| Volume | "alza il volume", "abbassa di 20", "volume al 30", "muta il pc", "abbassa Discord", "metti Spotify al 30" |
| Musica (qualsiasi lettore) | "prossima canzone", "canzone precedente", "metti in pausa la musica" |
| PC | "blocca il pc", "screenshot", "mostra il desktop", "cambia finestra", "chiudi questa finestra", "svuota il cestino" (con conferma), "metti il pc in sospensione" (con conferma) |
| Cartelle e impostazioni | "apri i download", "apri la cartella documenti", "apri le impostazioni del bluetooth" |
| Info sistema | "quanta ram sto usando", "uso della cpu", "temperatura della scheda video", "quanto spazio libero ho", "da quanto è acceso il pc", "che ip ho" |
| Timer e promemoria | "timer di 5 minuti", "ricordami tra 20 minuti di chiamare Marco", "ricordami alle 18 di…", "sveglia alle 7 e mezza", "che timer ho", "cancella i timer", "avvia/ferma il cronometro" |
| Calcoli e conversioni | "quanto fa 25 per 4", "il 20 per cento di 150", "radice quadrata di 81", "quanti chilometri sono 10 miglia", "converti 100 dollari in euro" (cambio del giorno) |
| Internet (gratis, senza chiavi) | "che tempo fa (domani) a Roma", "chi è Leonardo da Vinci", "cos'è un buco nero", "ultime notizie", "notizie di calcio", "come si dice buongiorno in inglese" (risponde con voce inglese), "traduci gli appunti" |
| Note e testo | "prendi nota che…", "leggimi le note", "leggimi gli appunti", "scrivi qui …" (detta nella finestra aperta), "copia", "incolla" |
| Giochi | "lancia una moneta", "tira due dadi", "numero a caso tra 1 e 10", "scegli tra pizza e sushi", "quanti giorni mancano a Natale" |

La città per il meteo si imposta nel pannello. I promemoria restano in `data/reminders.json`
anche se riavvii; suonano solo a PC acceso.

Per aggiungere un'abilità: una funzione con `@skill("nome", r"frase", ...)` in un modulo di
`jarvis/skills/`.

## Discord

Jarvis comanda l'app Discord con la tastiera, come faresti tu (niente bot, niente token,
nessun rischio di ban):

- "muta il microfono" / "smuta il microfono" (Ctrl+Shift+M), "assordati" / "riattiva l'audio" (Ctrl+Shift+D):
  porta Discord davanti, preme il tasto e torna alla finestra dov'eri;
- "vai nel canale generale", "apri la chat con Marco", "entra nel vocale Squad", "vai su memes su Discord":
  usa il cambio rapido di Discord (Ctrl+K);
- "scrivi a Marco: arrivo tra 10 minuti", "dì a Luca che sto arrivando", "scrivi su generale ciao a tutti":
  ti rilegge il messaggio e lo invia **solo col tuo sì**; prima di scrivere controlla dal titolo
  della finestra di essere nella chat giusta, altrimenti non invia niente.

Muto e assordati cambiano stato (come il tasto in Discord): Jarvis non sa se eri già mutato.
In gioco a schermo intero, portare Discord davanti può farti uscire dal gioco per un attimo:
imposta in Discord (Impostazioni → Tasti di scelta rapida) una scorciatoia **globale** per
"Attiva/disattiva microfono" e "Attiva/disattiva audio" e scrivila in
`config.json → discord.mute_hotkey` / `deafen_hotkey` (es. `"ctrl+shift+f9"`): così Jarvis
la preme senza cambiare finestra.

## Chiacchiere

Le frasi stanno in `config.json → chat.topics`: ogni argomento ha i `patterns` (cosa
dici) e le `replies` (cosa risponde, scelta a caso). Segnaposto: `{nome}`
(`chat.user_name`), `{saluto}` (buongiorno/buon pomeriggio/buonasera), `{ora}`, `{data}`.
Se la risposta finisce con "?", Jarvis ascolta per `chat.follow_up_seconds` secondi la tua
risposta senza bisogno di ridire "Jarvis". Le chiacchiere libere arriveranno con l'AI locale.

## Requisiti

- Windows 10/11
- Python 3.10 – 3.12 ([python.org](https://www.python.org/downloads/), spunta *Add to PATH*)
- Un microfono
- Facoltativo: GPU NVIDIA con driver aggiornati (testato per RTX 4060 Ti). Senza GPU usa la CPU.

## Installazione

**Veloce (PC nuovo)**: clona la repo e lancia lo script, che crea `.venv`, installa le dipendenze e
mette il collegamento "Jarvis" sul Desktop:

```powershell
git clone https://github.com/Dxveblud/jarvis-voice.git
```

```powershell
cd jarvis-voice; powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

**A mano**, da PowerShell nella cartella del progetto:

```powershell
py -3.12 -m venv .venv
```

```powershell
.\.venv\Scripts\Activate.ps1
```

```powershell
pip install -r requirements.lock
```

`requirements.lock` ha le versioni esatte (sempre uguali); `requirements.txt` solo i limiti.
Per la modalità `browser.mode = "playwright"` serve anche `pip install -r requirements-playwright.txt`.

Se PowerShell blocca l'attivazione del venv:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Al primo avvio Whisper scarica il modello scelto (`small` ≈ 480 MB) nella cache
di Hugging Face; dalle volte successive parte offline.

### Voce

Di default Jarvis parla con **Diego**, una voce neurale Microsoft (pacchetto
`edge-tts`): gratis, senza chiave, ma serve internet. Al servizio viene inviato
solo il testo della risposta, mai l'audio del microfono. Le frasi già dette
restano in cache in `.cache/tts`, quindi le risposte ricorrenti partono subito
anche offline.

Se internet manca, Jarvis ripiega da solo sulla voce di Windows (Elsa). Per usare
solo quella, tutto in locale, metti `tts.engine` a `"sapi"`.

Altre voci: `it-IT-GiuseppeMultilingualNeural`, `it-IT-IsabellaNeural`,
`it-IT-ElsaNeural` (in `tts.edge_voice`). Velocità e tono si regolano con
`tts.edge_rate` (es. `"+10%"`) e `tts.edge_pitch` (es. `"-5Hz"`).

Se all'avvio compare "Nessuna voce italiana di Windows", la riserva locale non ha
una voce italiana: installala da **Impostazioni → Ora e lingua → Voce → Aggiungi
voci → Italiano**.

## Avvio in background (consigliato)

Doppio clic su **Jarvis** (collegamento sul Desktop o `Jarvis.lnk` nella cartella).
Non si apre nessuna console: compare un'icona rotonda vicino all'orologio (se non la
vedi, è nella freccia ^ delle icone nascoste). Il colore dell'anello indica lo stato:
arancio = avvio, azzurro = in ascolto, grigio = in pausa, rosso = errore.

**Doppio clic sull'icona** apre il **pannello di controllo** (finestra a parte, solo sul tuo PC):
pausa ascolto, muto (Jarvis esegue ma non parla), scelta della voce, velocità, tono, volume,
"Prova voce", pausa che chiude la frase, sensibilità del microfono, nome, navigazione web,
avvio con Windows e ultimi comandi. Le modifiche valgono subito e si salvano in
`data/settings.json`, che vince su `config.json`.

Tasto destro sull'icona:

- **Pannello di controllo**;
- **Pausa ascolto**: Jarvis ignora tutto finché non lo riattivi (utile in call o in partita);
- **Mostra registro**: apre `data/jarvis.log`, con le righe "Sentito: ..." e gli errori;
- **Apri config.json**;
- **Avvia con Windows**: crea l'attività pianificata "Jarvis", che parte a ogni accesso come
  amministratore senza prompt UAC. Il prompt compare una volta sola, quando la attivi;
- **Esci** (oppure di' "Jarvis, esci").

Può girare un solo Jarvis alla volta: se provi ad aprirne un secondo te lo dice.

## Avvio da console (per il debug)

```powershell
python main.py
```

Resta in silenzio un secondo all'avvio (calibra il rumore di fondo), poi parla.

**Come amministratore**: doppio clic su `avvia_jarvis.bat`. Windows chiede conferma
una volta all'avvio, poi i programmi aperti da Jarvis (es. Gestione attività) non
mostrano più il prompt UAC, perché ereditano i permessi. Il prompt UAC non si può
compilare a voce: è su un desktop protetto che non accetta input simulati.

Altre modalità:

| Comando | A cosa serve |
|---|---|
| `python main.py --testo` | scrivi i comandi da tastiera, senza microfono (non serve dire "Jarvis") |
| `python main.py --muto` | non parla, scrive solo le risposte |
| `python main.py --microfoni` | elenca i microfoni; metti il numero in `config.json → audio.device` |
| `python main.py --storia` | riepilogo dei comandi registrati: più usati, non capiti, errori corretti |
| `python main.py -v` | log dettagliati (intent riconosciuto, GPU/CPU, ecc.) |

Test (senza microfono, girano anche su Linux e macOS):

```powershell
python -m unittest discover -s tests -v
```

Controlli del codice (`pip install -r requirements-dev.txt`):

```powershell
ruff check .
mypy
```

Su GitHub i test e i controlli partono da soli a ogni push (`.github/workflows/tests.yml`).

## Aggiungere comandi (config.json)

Non serve toccare il codice. Metti le tue aggiunte e il tuo nome in **`config.local.json`**
(copia `config.local.example.json`): resta solo sul tuo PC, non finisce su GitHub e vince su
`config.json`. Basta scrivere le chiavi che cambi: le sezioni si uniscono, le liste si sostituiscono.
Ordine: `config.json` → `config.local.json` → `data/settings.json` (pannello).
 Un **programma** si avvia in uno di tre modi:

```json
"obs": {
  "aliases": ["obs", "obs studio", "registrazione"],
  "say": "OBS",
  "path": "C:\\Program Files\\obs-studio\\bin\\64bit\\obs64.exe"
}
```

- `path`: percorso dell'eseguibile (si possono usare `%LOCALAPPDATA%`, `%APPDATA%`, …), con `args` facoltativi;
- `command`: un nome che Windows conosce già, come in Win+R (`notepad`, `chrome`, `calc`);
- `uri`: un link di protocollo, utile per i giochi (`steam://rungameid/<id>`, `uplay://launch/<id>/0`, `com.epicgames.launcher://apps/<id>?action=launch`).

Per poterlo **chiudere** a voce ("chiudi OBS") aggiungi il nome del processo, quello che
vedi in Gestione attività → Dettagli:

```json
"process": ["obs64.exe"],
"force_close": false
```

Jarvis prima lo chiude in modo gentile, come la X della finestra, quindi se c'è lavoro non
salvato il programma te lo chiede. Con `"force_close": true`, se il programma resta aperto
(Discord, Spotify e Steam con la X vanno nella barra delle icone) viene terminato a forza:
usalo solo per programmi dove non perdi niente. Esplora file e i processi di sistema non
vengono mai chiusi. Chiudere una sola scheda del browser ("chiudi YouTube") arriverà con il
controllo del browser.

Un **sito**:

```json
"reddit": { "aliases": ["reddit", "redit"], "say": "Reddit", "url": "https://www.reddit.com" }
```

Consigli:

- in `aliases` metti anche come Whisper potrebbe scrivere male il nome ("redit", "you tube");
- `say` è come Jarvis lo pronuncia nella conferma ("Fatto, ho aperto Reddit");
- nuovi modi di dire "apri" vanno in `verbs.open`;
- se dici un programma che non è nel config, Jarvis lo cerca tra i collegamenti
  del menu Start e del Desktop (disattivabile con `matching.search_start_menu`);
- se il JSON ha un errore (virgola mancante, ecc.) Jarvis all'avvio dice riga e colonna.

Rainbow Six Siege è configurato via Steam (`steam://rungameid/359550`). Se lo
hai su Ubisoft Connect sostituisci l'`uri` con `uplay://launch/635/0`.

## Registro comandi e correzioni (Jarvis impara da te)

Ogni comando finisce in `data/history.jsonl`, che resta solo sul tuo PC: cosa hai detto,
cosa ha capito Jarvis, com'è andata. Sono i dati da cui Jarvis imparerà le tue abitudini
(scorciatoie automatiche, esempi per l'AI, allenamento del modello).

Se Jarvis sbaglia, correggilo entro 45 secondi:

- "Jarvis, no, intendevo Spotify" → segna l'errore e apre Spotify
- "Jarvis, no" → "Ok, cosa intendevi?" → "Twitch"
- "Jarvis, sbagliato" e poi silenzio → segna solo l'errore

Per vedere cosa usi di più, cosa non capisce e quali errori hai corretto:

```powershell
python main.py --storia
```

Per non registrare niente: `history.enabled` a `false`. Per ricominciare da zero
basta cancellare `data/history.jsonl`.

## Impostazioni utili

| Chiave | Effetto |
|---|---|
| `stt.model` | `base` più veloce, `small` più preciso (default), `medium` ancora più preciso ma pesante |
| `stt.device` | `auto` (GPU se c'è), `cuda`, `cpu` |
| `audio.energy_threshold` | `null` = automatico; un numero (es. `0.02`) se reagisce troppo o troppo poco |
| `audio.silence_seconds` | quanta pausa chiude la frase |
| `tts.engine` | `edge` (voce neurale, online, con riserva locale) o `sapi` (solo voce di Windows) |
| `tts.edge_voice`, `tts.edge_rate`, `tts.edge_pitch` | voce neurale, velocità e tono |
| `tts.voice_hint`, `tts.rate` | voce di Windows preferita e velocità (riserva) |
| `power.dry_run` | `true` per provare la conferma di spegnimento senza spegnere davvero |
| `power.delay_seconds` | secondi prima dello spegnimento (tempo per dire "annulla spegnimento") |

## Struttura

```
jarvis_tray.pyw            avvio in background con l'icona (usato da Jarvis.lnk)
main.py                    avvio da console e modalità (voce, testo, muto, storia)
config.json                comandi e impostazioni di base
config.local.json          le tue aggiunte e il tuo nome (solo sul PC, vedi config.local.example.json)
jarvis/
  assistant.py             ciclo: ascolto → parola di attivazione → interpreta → esegue → risponde
  app.py                   montaggio di microfono, Whisper e assistente (console e icona)
  tray.py                  icona, menu, registro su file, un solo Jarvis alla volta
  autostart.py             attività pianificata per l'avvio con Windows
  config.py                lettura e controllo di config.json
  audio/listener.py        microfono con rilevamento inizio/fine frase
  stt/transcriber.py       faster-whisper, GPU con ripiego su CPU
  tts/speaker.py           sintesi vocale: edge-tts (Diego) con riserva pyttsx3
  nlu/base.py              Intent e interfaccia degli interpreti
  nlu/rules.py             interprete a regole (attivo)
  nlu/ai.py                interprete AI con chiave utente (predisposto)
  actions/                 programmi, siti, spegnimento + browser e mouse/tastiera (predisposti)
  memory/history.py        registro comandi e correzioni (data/history.jsonl)
  browser/commands.py      frasi di navigazione → passi (cerca, clicca, scrivi, catene)
  browser/bridge.py        ponte WebSocket locale verso l'estensione
  browser/extension_session.py  esegue i passi nel tuo Chrome tramite l'estensione
  browser/session.py       alternativa con Playwright (Chrome separato)
  utils/text.py            normalizzazione del testo
  utils/winapi.py          DLL di Windows, con segnaposto fuori da Windows (per i test)
chrome-extension/          estensione Jarvis per Chrome (Manifest V3, ID fisso; options.html per la porta)
  hud/                     interfaccia 3D: finestra (__main__.py), eventi (hub.py), pagina e sfera (static/)
  events.py                bacheca degli eventi (icona, HUD, pannello)
  conversation.py          modalità conversazione: finestra di ascolto, uscita, rumori
  confirmations.py         conferme configurabili
  audio/mixer.py           volume generale e delle app (mixer di Windows)
  input/recorder.py        registratore delle app per "Jarvis, impara"
  actions/email.py         Gmail
  actions/claude_bridge.py Claude Code in background
  skills/prefs.py          impostazioni a voce
  skills/screen.py         vista dello schermo
  skills/diagnostics.py    speed test e diagnosi della rete
  skills/analysis.py       modalità analisi (comandi di sola lettura)
  skills/teach.py          procedure imparate
  skills/discord_digest.py resoconto dei canali Discord
tests/                     test di interprete, registro, correzioni, configurazione, sicurezza e di ogni novità
requirements.lock          versioni esatte delle dipendenze (usato da setup.ps1)
```

## Predisposto per le fasi successive

- **Interprete AI** (`jarvis/nlu/ai.py`): `interpreter.mode` potrà essere
  `rules_then_ai` (regole prima, AI solo per le frasi non capite). La chiave si
  leggerà dalla variabile d'ambiente `JARVIS_AI_API_KEY`, mai da config.json.
- **Navigazione nelle pagine con Playwright** (`jarvis/actions/browser.py`, `modules.browser_control`).
- **Mouse e tastiera** (`jarvis/actions/input_control.py`, `modules.input_control`).

Nuove azioni: una funzione in `jarvis/actions/` registrata in `jarvis/actions/__init__.py`
con il nome del suo intent.

## Problemi comuni

- **Usa la CPU invece della GPU**: avvia con `-v` e leggi il messaggio di Whisper.
  Di solito mancano i pacchetti `nvidia-cublas-cu12` / `nvidia-cudnn-cu12`
  (sono in requirements.txt) o il driver NVIDIA è vecchio.
- **Il programma si chiude all'avvio senza errori** caricando su GPU: imposta
  `stt.device` a `cpu` e segnala il problema.
- **Non reagisce**: controlla in console le righe `Sentito: ...`. Se Whisper
  scrive "Jarvis" in un altro modo, aggiungilo a `wake_words`.
- **Reagisce a rumori**: alza `audio.energy_threshold` (es. `0.03`).
- **Microfono sbagliato**: `python main.py --microfoni` e imposta `audio.device`.
