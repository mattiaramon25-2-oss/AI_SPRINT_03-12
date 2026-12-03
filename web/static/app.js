/* Dalla riunione al piano: pagina unica, nessuna libreria.
   Regola: i testi entrano solo con textContent / createElement, mai come HTML.
   Gli id (compiti, rischi, persone, voci) restano chiavi: non si mostrano mai. */
"use strict";
(function () {

  // ── utilità ────────────────────────────────────────────────────────
  function el(tag, prop) {
    const n = document.createElement(tag);
    let valore;
    if (prop) {
      for (const k of Object.keys(prop)) {
        const v = prop[k];
        if (v === undefined || v === null || v === false) continue;
        if (k === "testo") n.textContent = String(v);
        else if (k === "classe") n.className = v;
        else if (k === "valore") valore = v;
        else if (k === "k") n.dataset.k = v;
        else if (k.slice(0, 2) === "on" && typeof v === "function") n.addEventListener(k.slice(2), v);
        else n.setAttribute(k, v === true ? "" : String(v));
      }
    }
    for (let i = 2; i < arguments.length; i++) aggiungi(n, arguments[i]);
    if (valore !== undefined) n.value = valore;
    return n;
  }

  function aggiungi(n, figlio) {
    if (figlio === null || figlio === undefined || figlio === false) return;
    if (Array.isArray(figlio)) { figlio.forEach(function (f) { aggiungi(n, f); }); return; }
    if (typeof figlio === "string" || typeof figlio === "number") n.appendChild(document.createTextNode(String(figlio)));
    else n.appendChild(figlio);
  }

  function aVideo(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ""));
    return m ? m[3] + "-" + m[2] + "-" + m[1] : String(iso || "");
  }

  function dataValida(v) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(v || ""));
    if (!m) return false;
    const anno = Number(m[1]);
    return anno >= 2020 && anno <= 2100;
  }

  function conta(x) {
    if (Array.isArray(x)) return x.length;
    const n = Number(x);
    return isNaN(n) ? 0 : n;
  }

  function testoDi(x) {
    if (x === null || x === undefined) return "";
    if (typeof x === "string" || typeof x === "number") return String(x);
    return String(x.testo || x.frase || x.descrizione || x.titolo || x.motivo || "");
  }

  const STATO_TASK = { aperto: "Aperto", in_corso: "In corso", completato: "Completato", bloccato: "Bloccato" };
  const IMPATTO = { alto: "Impatto alto", medio: "Impatto medio", basso: "Impatto basso" };
  const TIPO_EMAIL = { task: "Compito", invito: "Invito", sollecito: "Sollecito", stato: "Stato del piano", verbale: "Verbale" };
  const TIPO_VOCE = { task: "Compito", rischio: "Rischio", frase: "Frase della sintesi", presenza: "Presenza" };
  const LIVELLO = {
    PRONTO: { etichetta: "Pronto", classe: "pronto", luce: 2 },
    A_RISCHIO: { etichetta: "A rischio", classe: "rischio", luce: 1 },
    NON_PRONTO: { etichetta: "Non pronto", classe: "nonpronto", luce: 0 }
  };

  // ── chiamate al server ─────────────────────────────────────────────
  const FRASI = {
    400: "La richiesta non è valida.",
    403: "Richiesta rifiutata: apri il programma dall'indirizzo http://127.0.0.1.",
    404: "Non trovato.",
    409: "Non si può fare in questo momento.",
    413: "I file sono troppo grandi.",
    500: "Errore interno del programma: riprova."
  };

  function ErroreApi(messaggio, stato) {
    const e = new Error(messaggio);
    e.stato = stato;
    return e;
  }

  async function api(metodo, percorso, corpo) {
    const opz = { method: metodo, headers: { "Accept": "application/json" }, cache: "no-store" };
    if (corpo !== undefined) {
      opz.headers["Content-Type"] = "application/json";
      opz.body = JSON.stringify(corpo);
    }
    let r;
    try {
      r = await fetch(percorso, opz);
    } catch (e) {
      throw ErroreApi("Il programma non risponde: controlla che sia ancora acceso.", 0);
    }
    const testo = await r.text();
    let dati = null;
    try { dati = testo ? JSON.parse(testo) : null; } catch (e) { dati = null; }
    if (!r.ok) {
      const frase = (dati && typeof dati.errore === "string" && dati.errore) || FRASI[r.status] || "Qualcosa non ha funzionato (errore " + r.status + ").";
      throw ErroreApi(frase, r.status);
    }
    return dati;
  }

  // ── stato della pagina ─────────────────────────────────────────────
  const S = {
    stato: null,          // /api/stato
    analisi: null,        // {stato, passo, errore}
    vista: null,          // /api/proposta
    passo: 1,             // 1 audio, 2 rivedi, 3 approva
    file: [],             // File scelti (restano in memoria)
    esempio: "",
    giorno: "",
    ora: "",
    esempi: null,
    approvatore: "",
    anteprima: null,
    erroreAnteprima: "",
    scelte: new Set(),
    esito: null,
    occupato: false,
    inAttesa: false,      // un'analisi seguita da questa pagina: quando è pronta si passa a Rivedi
    sintesiInCorso: false
  };

  // ── messaggi ───────────────────────────────────────────────────────
  function avviso(testo, tipo) {
    tipo = tipo || "errore";
    const box = document.getElementById("messaggi");
    box.replaceChildren();
    if (!testo) return;
    box.appendChild(el("div", { classe: "messaggio " + tipo, role: tipo === "errore" ? "alert" : "status" },
      el("span", { testo: testo }),
      el("button", { type: "button", classe: "piccolo", onclick: function () { box.replaceChildren(); } }, "Chiudi")));
  }

  // ── testata ────────────────────────────────────────────────────────
  async function aggiornaStato() {
    try {
      S.stato = await api("GET", "/api/stato");
      if (S.stato && S.stato.analisi) S.analisi = S.stato.analisi;
    } catch (e) {
      S.stato = null;
    }
    disegnaTestata();
    if (S.analisi && S.analisi.stato === "in_corso") avviaSorveglianza();
  }

  function frasiGiorni(n) {
    if (typeof n !== "number") return "";
    if (n > 1) return "mancano " + n + " giorni";
    if (n === 1) return "manca 1 giorno";
    if (n === 0) return "è oggi";
    if (n === -1) return "si è svolto ieri";
    return "si è svolto " + (-n) + " giorni fa";
  }

  function disegnaTestata() {
    const ev = document.getElementById("evento");
    const sv = document.getElementById("servizi");
    const st = S.stato;
    if (!st) {
      ev.replaceChildren(el("span", { classe: "nome" }, "Programma non raggiungibile"));
      sv.replaceChildren(el("span", { classe: "spia errore" }, "Server spento o irraggiungibile"));
      return;
    }
    const e = st.evento || {};
    ev.replaceChildren(
      el("span", { classe: "nome" }, e.nome || "Evento senza nome"),
      e.luogo ? el("span", { classe: "dettaglio" }, e.luogo) : null,
      e.data ? el("span", { classe: "dettaglio" }, aVideo(e.data)) : null,
      el("span", { classe: "mancano" }, frasiGiorni(e.giorni_mancanti))
    );

    const spie = [];
    const a = S.analisi || st.analisi || {};
    if (a.stato === "in_corso") spie.push(el("span", { classe: "spia lavora" }, "Analisi in corso" + (a.passo ? ": " + a.passo : "")));
    else if (a.stato === "pronta") spie.push(el("span", { classe: "spia lavora" }, el("a", { href: "#/nuova" }, "Riunione da approvare")));
    else if (a.stato === "errore") spie.push(el("span", { classe: "spia errore" }, el("a", { href: "#/nuova" }, "Analisi non riuscita")));
    else spie.push(el("span", { classe: "spia" }, "Nessuna analisi in corso"));

    const m = st.modello || {};
    if (st.nodi_finti) spie.push(el("span", { classe: "spia no" }, "Modello: nodi finti (prova)"));
    else if (m.pronto) spie.push(el("span", { classe: "spia ok" }, "Modello: pronto" + (m.motore ? " (" + m.motore + ")" : "")));
    else spie.push(el("span", { classe: "spia no" }, "Modello: manca la chiave nel file .env"));

    if (st.mailpit) spie.push(el("span", { classe: "spia ok" }, "Mailpit: acceso"));
    else spie.push(el("span", { classe: "spia no" }, "Mailpit spento: le email finiscono in outbox"));
    sv.replaceChildren.apply(sv, spie);
  }

  // ── sorveglianza dell'analisi (ogni secondo, solo mentre lavora) ──
  let timer = null;
  function avviaSorveglianza() {
    if (timer) return;
    timer = setTimeout(sorveglia, 1000);
  }

  async function sorveglia() {
    timer = null;
    const prima = S.analisi && S.analisi.stato;
    try {
      S.analisi = await api("GET", "/api/analisi");
    } catch (e) {
      timer = setTimeout(sorveglia, 2000);
      return;
    }
    disegnaTestata();
    const qui = rotta().nome === "nuova";
    if (S.analisi.stato === "in_corso") {
      S.inAttesa = true;
      timer = setTimeout(sorveglia, 1000);
      if (qui && S.passo === 1) disegna();
      return;
    }
    if (prima === "in_corso" || S.inAttesa) {
      if (S.analisi.stato === "pronta" && S.inAttesa) {
        S.inAttesa = false;
        S.passo = 2;
        await caricaProposta();
      }
      if (S.analisi.stato !== "pronta") S.inAttesa = false;
      if (qui) disegna();
    }
  }

  // ── instradamento ──────────────────────────────────────────────────
  function rotta() {
    const h = location.hash.replace(/^#\/?/, "");
    const parti = h.split("/");
    let arg = "";
    try { arg = parti[1] ? decodeURIComponent(parti[1]) : ""; } catch (e) { arg = ""; }
    return { nome: parti[0] || "panoramica", arg: arg };
  }

  function segnaMenu(nome) {
    document.querySelectorAll(".menu a").forEach(function (a) {
      if (a.dataset.rotta === nome) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
  }

  let generazione = 0;
  async function disegna() {
    const g = ++generazione;
    const r = rotta();
    segnaMenu(r.nome);
    const pagina = document.getElementById("pagina");
    let contenuto;
    try {
      if (r.nome === "panoramica") contenuto = await paginaPanoramica();
      else if (r.nome === "nuova") contenuto = await paginaNuova();
      else if (r.nome === "riunioni" && r.arg) contenuto = await paginaRiunione(r.arg);
      else if (r.nome === "riunioni") contenuto = await paginaRiunioni();
      else if (r.nome === "rubrica") contenuto = await paginaRubrica();
      else contenuto = el("div", null, el("h1", { tabindex: "-1" }, "Pagina non trovata"),
        el("p", null, el("a", { href: "#/panoramica" }, "Torna alla panoramica")));
    } catch (e) {
      contenuto = el("div", null, el("h1", { tabindex: "-1" }, "Non riesco a mostrare la pagina"),
        el("div", { classe: "riquadro rosso", role: "alert" }, el("p", null, e.message)),
        el("button", { type: "button", onclick: disegna }, "Riprova"));
    }
    if (g !== generazione) return;
    sostituisci(pagina, contenuto);
  }

  // Ridisegna conservando il campo attivo (chiave data-k), il testo che si sta scrivendo e lo scorrimento.
  function sostituisci(pagina, nodo) {
    const att = document.activeElement;
    let k = null, testo = null, sel = null;
    if (att && att.dataset && att.dataset.k && pagina.contains(att)) {
      k = att.dataset.k;
      if ((att.tagName === "INPUT" && att.type === "text") || att.tagName === "TEXTAREA") {
        testo = att.value;
        try { sel = [att.selectionStart, att.selectionEnd]; } catch (e) { sel = null; }
      }
    }
    const y = window.scrollY;
    pagina.replaceChildren(nodo);
    if (k) {
      const nuovo = Array.prototype.find.call(pagina.querySelectorAll("[data-k]"), function (n) { return n.dataset.k === k; });
      if (nuovo) {
        if (testo !== null) nuovo.value = testo;
        nuovo.focus({ preventScroll: true });
        if (sel) { try { nuovo.setSelectionRange(sel[0], sel[1]); } catch (e) { /* non serve */ } }
      }
    }
    window.scrollTo(0, y);
  }

  window.addEventListener("hashchange", async function () {
    avviso("");
    if (rotta().nome !== "nuova") S.esito = null;   // l'esito dell'invio resta solo finché si è su Nuova riunione
    window.scrollTo(0, 0);
    aggiornaStato();
    await disegna();
    const h1 = document.querySelector("#pagina h1");
    if (h1) h1.focus({ preventScroll: true });
  });

  // ── componenti comuni ──────────────────────────────────────────────
  function foglio(titolo, nota) {
    const sez = el("section", { classe: "foglio" });
    sez.appendChild(el("div", { classe: "testa" }, el("h2", null, titolo), nota ? el("span", { classe: "nota" }, nota) : null));
    for (let i = 2; i < arguments.length; i++) aggiungi(sez, arguments[i]);
    return sez;
  }

  function riga(etichetta) {
    const r = el("div", { classe: "riga" }, el("div", { classe: "etichetta" }, etichetta));
    const v = el("div", { classe: "valore" });
    for (let i = 1; i < arguments.length; i++) aggiungi(v, arguments[i]);
    r.appendChild(v);
    return r;
  }

  function vuoto(testo) { return el("p", { classe: "vuoto" }, testo); }

  function semaforo(sem, chiave) {
    sem = sem || {};
    const info = LIVELLO[sem.livello] || null;
    const etichetta = sem.etichetta || (info ? info.etichetta : "Non calcolato");
    const motivi = Array.isArray(sem.motivi) ? sem.motivi : [];
    const luci = el("span", { classe: "luci", role: "img", "aria-label": "Semaforo: " + etichetta });
    const forme = ["nonpronto", "rischio", "pronto"];
    for (let i = 0; i < 3; i++) {
      const accesa = info && info.luce === i;
      luci.appendChild(el("span", { classe: "luce" + (accesa ? " accesa " + forme[i] : ""), "aria-hidden": "true" }));
    }
    const elenco = el("ul", { classe: "motivi", id: "motivi-" + chiave, hidden: true });
    motivi.forEach(function (m) { elenco.appendChild(el("li", null, testoDi(m))); });
    const contenitore = el("div");
    const riga1 = el("div", { classe: "semaforo" }, luci,
      el("span", { classe: "etichetta-stato " + (info ? info.classe : "") }, etichetta));
    if (motivi.length) {
      const b = el("button", { type: "button", classe: "collegamento", "aria-expanded": "false", "aria-controls": "motivi-" + chiave });
      const frase = motivi.length === 1 ? "1 motivo" : motivi.length + " motivi";
      b.textContent = frase + " · vedi";
      b.addEventListener("click", function () {
        const aperto = elenco.hidden;
        elenco.hidden = !aperto;
        b.setAttribute("aria-expanded", aperto ? "true" : "false");
        b.textContent = frase + (aperto ? " · nascondi" : " · vedi");
      });
      riga1.appendChild(b);
    } else {
      riga1.appendChild(el("span", { classe: "secondario" }, "nessun motivo di allarme"));
    }
    contenitore.appendChild(riga1);
    contenitore.appendChild(elenco);
    if (sem.nota) contenitore.appendChild(el("p", { classe: "nota-direzione" }, "Nota per la direzione: " + sem.nota));
    return contenitore;
  }

  async function copia(testo, bottone) {
    let fatto = false;
    try {
      await navigator.clipboard.writeText(testo);
      fatto = true;
    } catch (e) {
      const t = el("textarea", { "aria-hidden": "true" });
      t.value = testo;
      document.body.appendChild(t);
      t.select();
      try { fatto = document.execCommand("copy"); } catch (e2) { fatto = false; }
      t.remove();
    }
    bottone.textContent = fatto ? "Copiato" : "Copia non riuscita: seleziona il testo";
    setTimeout(function () { bottone.textContent = "Copia"; }, 2500);
  }

  function bloccoWhatsapp(testo, k) {
    const area = el("textarea", { classe: "whatsapp", readonly: true, id: "wa-" + k, "aria-label": "Testo per WhatsApp" });
    area.value = testo || "";
    const b = el("button", { type: "button", onclick: function () { copia(area.value, b); } }, "Copia");
    return el("div", null, area, el("div", { classe: "azioni" }, b));
  }

  // ── Panoramica ─────────────────────────────────────────────────────
  async function paginaPanoramica() {
    const d = await api("GET", "/api/panoramica");
    const pag = el("div");
    pag.appendChild(el("h1", { tabindex: "-1" }, "Panoramica"));
    pag.appendChild(foglio("Stato dell'evento", null, semaforo(d.semaforo, "panoramica")));

    const compiti = (d.compiti || []).filter(function (c) { return c.stato !== "completato"; });
    const fatti = (d.compiti || []).length - compiti.length;
    const senza = compiti.filter(function (c) { return !c.responsabile || c.responsabile === "Da assegnare"; }).length;
    let nota = compiti.length + (compiti.length === 1 ? " aperto" : " aperti");
    if (senza) nota += " · " + senza + " senza responsabile";
    if (fatti) nota += " · " + fatti + (fatti === 1 ? " completato" : " completati");
    const sezC = foglio("Compiti aperti", nota);
    if (!compiti.length) sezC.appendChild(vuoto("Nessun compito aperto."));
    else {
      const corpo = el("tbody");
      compiti.forEach(function (c) {
        const manca = !c.responsabile || c.responsabile === "Da assegnare";
        corpo.appendChild(el("tr", { classe: manca ? "senza-resp" : "" },
          el("td", null, c.titolo),
          el("td", null, manca ? el("span", { classe: "manca" }, "! Da assegnare") : c.responsabile),
          el("td", null, c.reparto || ""),
          el("td", null, c.scadenza ? aVideo(c.scadenza) : el("span", { classe: "manca" }, "! Senza data")),
          el("td", null, STATO_TASK[c.stato] || c.stato || ""),
          el("td", null,
            c.critico ? el("span", { classe: "segno rosso" }, "Critico") : null,
            c.da_confermare ? el("span", { classe: "segno ambra" }, "Da confermare") : null)));
      });
      sezC.appendChild(el("div", { classe: "scorre" }, el("table", null,
        el("thead", null, el("tr", null,
          el("th", { scope: "col" }, "Compito"), el("th", { scope: "col" }, "Responsabile"),
          el("th", { scope: "col" }, "Reparto"), el("th", { scope: "col" }, "Scadenza"),
          el("th", { scope: "col" }, "Stato"), el("th", { scope: "col" }, "Segni"))),
        corpo)));
    }
    pag.appendChild(sezC);

    const rischi = d.rischi || [];
    const conAzione = rischi.filter(function (r) { return r.azione; }).length;
    const sezR = foglio("Rischi aperti", rischi.length + (rischi.length === 1 ? " aperto" : " aperti") + " · " + conAzione + " con azione");
    if (!rischi.length) sezR.appendChild(vuoto("Nessun rischio aperto."));
    rischi.forEach(function (r) {
      sezR.appendChild(riga(IMPATTO[r.impatto] || "Impatto non indicato",
        el("div", null, r.descrizione),
        el("div", { classe: "secondario" }, r.azione ? "Azione: " + r.azione : el("span", { classe: "manca" }, "! Nessuna azione decisa"))));
    });
    pag.appendChild(sezR);

    pag.appendChild(el("div", { classe: "azioni" },
      el("a", { classe: "bottone primario", href: "/api/piano.csv", download: "piano.csv" }, "Scarica il piano per Excel")));
    return pag;
  }

  // ── Nuova riunione ─────────────────────────────────────────────────
  function passi(n) {
    const nomi = ["1. Audio", "2. Rivedi", "3. Approva e invia"];
    const ol = el("ol", { classe: "passi", "aria-label": "Passi della nuova riunione" });
    nomi.forEach(function (nome, i) {
      ol.appendChild(el("li", { "aria-current": i + 1 === n ? "step" : null }, nome));
    });
    return ol;
  }

  async function caricaProposta() {
    try {
      S.vista = await api("GET", "/api/proposta");
    } catch (e) {
      if (e.stato === 404) { S.vista = null; S.passo = 1; }
      else throw e;
    }
  }

  async function paginaNuova() {
    const pag = el("div");
    pag.appendChild(el("h1", { tabindex: "-1" }, "Nuova riunione"));

    if (S.esito) { pag.appendChild(passi(3)); pag.appendChild(vistaEsito()); return pag; }

    S.analisi = await api("GET", "/api/analisi");
    const st = S.analisi.stato;

    if (st === "in_corso") { S.inAttesa = true; pag.appendChild(passi(1)); pag.appendChild(vistaInCorso()); avviaSorveglianza(); return pag; }
    if (st === "errore") { S.inAttesa = false; pag.appendChild(passi(1)); pag.appendChild(vistaErrore()); return pag; }
    if (st === "pronta") {
      if (S.inAttesa) { S.inAttesa = false; S.passo = 2; }
      if (S.passo === 1) { pag.appendChild(passi(1)); pag.appendChild(vistaDaRiprendere()); return pag; }
      if (!S.vista) await caricaProposta();
      if (!S.vista) { pag.appendChild(passi(1)); pag.appendChild(await moduloAudio()); return pag; }
      if (S.passo === 3) { pag.appendChild(passi(3)); pag.appendChild(vistaApprova()); return pag; }
      pag.appendChild(passi(2)); pag.appendChild(vistaRivedi()); return pag;
    }
    S.vista = null;
    S.passo = 1;
    S.inAttesa = false;
    pag.appendChild(passi(1));
    pag.appendChild(await moduloAudio());
    return pag;
  }

  function vistaInCorso() {
    const a = S.analisi || {};
    return foglio("Gli agenti stanno lavorando", null,
      el("div", { classe: "attesa", role: "status", "aria-live": "polite" },
        el("span", { classe: "punto", "aria-hidden": "true" }),
        el("span", null, a.passo ? "Passo attuale: " + a.passo : "Avvio dell'analisi…")),
      el("p", { classe: "aiuto" }, "La pagina si aggiorna da sola. Gli agenti preparano una proposta: nulla viene salvato o inviato finché una persona non approva."),
      el("div", { classe: "azioni" },
        el("button", { type: "button", classe: "pericolo", onclick: scartaAnalisi }, "Annulla l'analisi")));
  }

  function vistaErrore() {
    const a = S.analisi || {};
    return foglio("L'analisi non è riuscita", null,
      el("div", { classe: "riquadro rosso", role: "alert" }, el("p", null, a.errore || "Errore sconosciuto.")),
      el("div", { classe: "azioni" },
        el("button", { type: "button", classe: "primario", onclick: scartaAnalisi }, "Ricomincia")));
  }

  function vistaDaRiprendere() {
    return foglio("C'è una riunione da approvare", null,
      el("p", null, "Una proposta è già pronta e non è ancora stata approvata. Riprendila per rivederla, oppure scartala per analizzare un'altra riunione."),
      el("div", { classe: "azioni" },
        el("button", { type: "button", classe: "primario", onclick: async function () {
          S.passo = 2;
          try { await caricaProposta(); } catch (e) { avviso(e.message); }
          disegna();
        } }, "Riprendi"),
        el("button", { type: "button", classe: "pericolo", onclick: scartaAnalisi }, "Scarta")));
  }

  async function scartaAnalisi() {
    if (!window.confirm("Scartare l'analisi e la proposta? Nulla verrà salvato né inviato.")) return;
    try {
      await api("DELETE", "/api/analisi");
      S.vista = null; S.passo = 1; S.anteprima = null; S.approvatore = ""; S.erroreAnteprima = "";
      avviso("Analisi scartata.", "info");
    } catch (e) { avviso(e.message); }
    await aggiornaStato();
    disegna();
  }

  const LIMITE_BYTE = 58 * 1024 * 1024; // in base64 diventano circa 78 MB: il server accetta fino a 80 MB

  function puoAnalizzare() {
    if (!dataValida(S.giorno)) return { ok: false, perche: "Scegli il giorno della riunione (dal 2020 in poi)." };
    const finti = S.stato && S.stato.nodi_finti;
    if (!S.file.length && !S.esempio && !finti) return { ok: false, perche: "Scegli un file audio o un esempio." };
    return { ok: true, perche: "" };
  }

  async function moduloAudio() {
    if (S.esempi === null) {
      try { S.esempi = await api("GET", "/api/audio-esempi"); } catch (e) { S.esempi = []; }
    }
    const finti = S.stato && S.stato.nodi_finti;
    const form = el("form", { classe: "foglio", novalidate: true });
    form.appendChild(el("div", { classe: "testa" }, el("h2", null, "Registrazione della riunione"),
      el("span", { classe: "nota" }, "L'audio resta nella memoria del programma: non viene salvato su disco.")));

    // file
    const inFile = el("input", { type: "file", id: "f-audio", multiple: true, accept: ".mp3,.m4a,.wav,.ogg,.webm,audio/*", "aria-describedby": "f-audio-aiuto" });
    inFile.addEventListener("change", function () {
      const nuovi = Array.prototype.slice.call(inFile.files || []);
      if (nuovi.length) { S.file = S.file.concat(nuovi); S.esempio = ""; }
      disegna();
    });
    const elenco = el("ul", { classe: "parti" });
    S.file.forEach(function (f, i) {
      elenco.appendChild(el("li", null,
        el("span", null, "Parte " + (i + 1) + ": " + f.name + " (" + (f.size / 1048576).toFixed(1).replace(".", ",") + " MB)"),
        el("button", { type: "button", classe: "piccolo", onclick: function () { S.file.splice(i, 1); disegna(); } }, "Togli")));
    });
    form.appendChild(riga(el("label", { for: "f-audio" }, "File audio"),
      inFile,
      el("p", { classe: "aiuto", id: "f-audio-aiuto" }, "Puoi scegliere più parti della stessa riunione: vengono unite nell'ordine dell'elenco. Massimo 15 minuti in tutto."),
      S.file.length ? elenco : null));

    // esempio
    const esempi = S.esempi || [];
    const sel = el("select", { id: "f-esempio", k: "esempio" }, el("option", { value: "" }, esempi.length ? "Nessun esempio" : "Nessun esempio disponibile"));
    esempi.forEach(function (n) { sel.appendChild(el("option", { value: n }, n)); });
    sel.value = S.esempio;
    sel.disabled = !esempi.length;
    sel.addEventListener("change", function () {
      S.esempio = sel.value;
      if (S.esempio) S.file = [];
      disegna();
    });
    form.appendChild(riga(el("label", { for: "f-esempio" }, "Oppure un esempio"), sel,
      el("p", { classe: "aiuto" }, "Registrazioni di prova con dati inventati.")));

    // giorno e ora
    const giorno = el("input", { type: "date", id: "f-giorno", k: "giorno", min: "2020-01-01", max: "2100-12-31", required: true, "aria-describedby": "f-giorno-aiuto" });
    giorno.value = S.giorno;
    const ora = el("input", { type: "time", id: "f-ora", k: "ora" });
    ora.value = S.ora;
    form.appendChild(riga(el("label", { for: "f-giorno" }, "Giorno della riunione"), giorno,
      el("p", { classe: "aiuto", id: "f-giorno-aiuto" }, "Obbligatorio: serve agli agenti per capire scadenze come «venerdì» o «tra una settimana».")));
    form.appendChild(riga(el("label", { for: "f-ora" }, "Ora (facoltativa)"), ora));

    const bottone = el("button", { type: "submit", classe: "primario", "aria-describedby": "f-perche" }, "Analizza");
    const perche = el("span", { classe: "aiuto", id: "f-perche" });
    function aggiornaBottone() {
      const p = puoAnalizzare();
      bottone.disabled = !p.ok || S.occupato;
      perche.textContent = p.perche;
    }
    giorno.addEventListener("input", function () { S.giorno = giorno.value; aggiornaBottone(); });
    giorno.addEventListener("change", function () { S.giorno = giorno.value; aggiornaBottone(); });
    ora.addEventListener("input", function () { S.ora = ora.value; });
    ora.addEventListener("change", function () { S.ora = ora.value; });
    aggiornaBottone();

    form.addEventListener("submit", function (ev) { ev.preventDefault(); analizza(bottone, perche); });
    form.appendChild(el("div", { classe: "azioni" }, bottone, perche));
    if (finti) form.appendChild(el("p", { classe: "aiuto" }, "Modalità di prova (nodi finti): l'audio non è obbligatorio, si usa la trascrizione di esempio."));

    const salvati = foglio("Risultati salvati", null,
      el("p", null, "Se hai usato «Salva risultati» in una riunione precedente, puoi riprenderla da qui senza rifare l'analisi."),
      el("div", { classe: "azioni" }, el("button", { type: "button", onclick: caricaSalvati }, "Carica risultati salvati")));

    return el("div", null, form, salvati);
  }

  function leggiBase64(file) {
    return new Promise(function (ok, ko) {
      const r = new FileReader();
      r.onload = function () {
        const s = String(r.result || "");
        ok({ nome: file.name, base64: s.slice(s.indexOf(",") + 1) });
      };
      r.onerror = function () { ko(new Error("Non riesco a leggere il file " + file.name + ".")); };
      r.readAsDataURL(file);
    });
  }

  async function analizza(bottone, perche) {
    const p = puoAnalizzare();
    if (!p.ok || S.occupato) return;
    const totale = S.file.reduce(function (s, f) { return s + f.size; }, 0);
    if (totale > LIMITE_BYTE) { avviso("I file insieme sono troppo grandi: il massimo è circa 58 MB."); return; }
    S.occupato = true;
    bottone.disabled = true;
    perche.textContent = S.file.length ? "Lettura dei file…" : "Avvio…";
    try {
      const corpo = { data: S.giorno, ora: S.ora || "" };
      if (S.file.length) corpo.parti = await Promise.all(S.file.map(leggiBase64));
      else if (S.esempio) corpo.esempio = S.esempio;
      else corpo.parti = [];
      perche.textContent = "Invio al programma…";
      await api("POST", "/api/analisi", corpo);
      S.file = [];
      S.vista = null;
      S.passo = 1;
      S.analisi = { stato: "in_corso", passo: "", errore: "" };
      S.inAttesa = true;
      avviso("");
      disegnaTestata();
      avviaSorveglianza();
    } catch (e) {
      avviso(e.message);
    } finally {
      S.occupato = false;
    }
    disegna();
  }

  async function caricaSalvati() {
    try {
      await api("POST", "/api/paracadute/carica");
      S.passo = 2;
      await caricaProposta();
      avviso("Risultati salvati caricati: rivedili prima di approvare.", "ok");
    } catch (e) {
      avviso(e.message);
    }
    await aggiornaStato();
    disegna();
  }

  // ── correzioni: una alla volta, in coda ────────────────────────────
  let coda = Promise.resolve();
  function inCoda(lavoro) {
    coda = coda.then(lavoro).catch(function () { /* già gestito */ });
    return coda;
  }

  function correggi(azione) {
    return inCoda(async function () {
      try {
        S.vista = await api("POST", "/api/proposta/correggi", azione);
        S.anteprima = null;
      } catch (e) {
        avviso(e.message);
        if (e.stato === 404) { S.vista = null; S.passo = 1; }
      }
      await disegna();
    });
  }

  function persone() { return (S.vista && S.vista.persone) || []; }

  function nomePersona(id) {
    const p = persone().find(function (x) { return x.id === id; });
    return p ? p.nome : "";
  }

  function sceltaPersona(k, valore, etichetta, quando, vuota) {
    const s = el("select", { k: k, "aria-label": etichetta }, el("option", { value: "" }, vuota || "Da assegnare"));
    persone().forEach(function (p) {
      s.appendChild(el("option", { value: p.id }, p.reparto ? p.nome + " · " + p.reparto : p.nome));
    });
    s.value = persone().some(function (p) { return p.id === valore; }) ? valore : "";
    s.addEventListener("change", function () { quando(s.value); });
    return s;
  }

  function sceltaData(k, iso, etichetta, quando) {
    const i = el("input", { type: "date", k: k, min: "2020-01-01", max: "2100-12-31", "aria-label": etichetta });
    i.value = dataValida(iso) ? iso : "";
    i.addEventListener("change", function () {
      // mentre si scrive l'anno il browser passa da 0002, 0020…: si manda solo una data dal 2020 in poi
      if (dataValida(i.value)) quando(i.value);
    });
    return i;
  }

  function vistaRivedi() {
    const v = S.vista;
    const pag = el("div");
    pag.appendChild(el("p", { classe: "secondario" },
      "Riunione del " + aVideo(v.data) + (v.ora ? " alle " + v.ora : "") + ". Gli agenti hanno preparato una proposta: controllala e correggila. Ogni modifica ricalcola subito semaforo e verbale."));

    const nuovi = v.compiti_nuovi || [];
    const idNuovi = new Set(nuovi.map(function (t) { return t.id; }));

    // Da chiarire
    const buchi = v.buchi || [];
    if (buchi.length) {
      const sez = foglio("Da chiarire", buchi.length + (buchi.length === 1 ? " casella da riempire" : " caselle da riempire"));
      buchi.forEach(function (b, i) {
        const chi = b.campo === "assegnatario_id" || b.domanda === "Chi?";
        let controllo;
        if (chi) {
          controllo = sceltaPersona("buco-chi-" + b.id, "", "Chi se ne occupa: " + b.titolo, function (pid) {
            if (!pid) return;
            if (idNuovi.has(b.id)) correggi({ azione: "modifica_task", id: b.id, campo: "assegnatario_id", valore: pid });
            else correggi({ azione: "riassegna", id: b.id, persona_id: pid });
          }, "Scegli la persona");
        } else {
          controllo = sceltaData("buco-giorno-" + b.id, "", "Quale giorno: " + b.titolo, function (d) {
            if (idNuovi.has(b.id)) correggi({ azione: "modifica_task", id: b.id, campo: "scadenza", valore: d });
            else correggi({ azione: "scadenza", id: b.id, valore: d });
          });
        }
        sez.appendChild(el("div", { classe: "voce", k: "buco-" + i },
          el("div", null, el("div", { classe: "titolo" }, b.titolo), el("p", { classe: "motivo" }, chi ? "Chi? Nessuno se ne occupa." : "Quale giorno? Manca la scadenza.")),
          el("div", { classe: "bottoni" }, controllo,
            idNuovi.has(b.id) ? el("button", { type: "button", classe: "pericolo piccolo", onclick: function () {
              if (window.confirm("Eliminare il compito «" + b.titolo + "»?")) correggi({ azione: "togli_task", id: b.id });
            } }, "Elimina") : null)));
      });
      pag.appendChild(sez);
    }

    // Controllato dagli agenti
    const acc = v.accantonati || [];
    if (acc.length) {
      const daDecidere = acc.filter(function (a) { return !a.decisione; }).length;
      const sez = foglio("Controllato dagli agenti: decidi tu", daDecidere ? daDecidere + " da decidere" : "tutte decise");
      sez.appendChild(el("p", { classe: "aiuto" }, "Gli agenti hanno messo da parte queste voci e spiegano perché. Non le scartano da soli: decidi tu."));
      acc.forEach(function (a) {
        const presenza = a.tipo === "presenza";
        const togli = presenza ? "Era assente" : "Giusto, non aggiungere";
        const tieni = presenza ? "Era presente" : "Aggiungi lo stesso";
        let bottoni;
        if (!a.decisione) {
          bottoni = [
            el("button", { type: "button", classe: "piccolo", k: "dec-togli-" + a.id, onclick: function () { correggi({ azione: "decidi", id: a.id, decisione: "togli" }); } }, togli),
            el("button", { type: "button", classe: "piccolo", k: "dec-tieni-" + a.id, onclick: function () { correggi({ azione: "decidi", id: a.id, decisione: "tieni" }); } }, tieni)
          ];
        } else {
          bottoni = [
            el("span", { classe: "segno " + (a.decisione === "tieni" ? "verde" : "grigio") }, "Deciso: " + (a.decisione === "tieni" ? tieni : togli)),
            el("button", { type: "button", classe: "piccolo", k: "dec-ripensa-" + a.id, onclick: function () { correggi({ azione: "decidi", id: a.id, decisione: "" }); } }, "Ripensaci")
          ];
        }
        sez.appendChild(el("div", { classe: "voce" },
          el("div", null,
            el("span", { classe: "segno grigio" }, TIPO_VOCE[a.tipo] || "Voce"),
            el("span", { classe: "titolo" }, a.titolo),
            el("p", { classe: "motivo" }, "Perché: " + (a.motivo || "non indicato"))),
          el("div", { classe: "bottoni" }, bottoni)));
      });
      pag.appendChild(sez);
    }

    // Da controllare
    const dv = v.da_verificare || [];
    if (dv.length) {
      const ul = el("ul", { classe: "elenco-semplice" });
      dv.forEach(function (x) { ul.appendChild(el("li", null, testoDi(x))); });
      pag.appendChild(foglio("Da controllare", "frasi da verificare a voce", ul));
    }

    // Compiti nuovi
    const sezT = foglio("Compiti nuovi", nuovi.length + (nuovi.length === 1 ? " compito" : " compiti"));
    if (!nuovi.length) sezT.appendChild(vuoto("Nessun compito nuovo."));
    else {
      const corpo = el("tbody");
      nuovi.forEach(function (t) {
        const manca = !persone().some(function (p) { return p.id === t.assegnatario_id; });
        const titolo = el("input", { type: "text", k: "t-titolo-" + t.id, "aria-label": "Titolo del compito" });
        titolo.value = t.titolo || "";
        titolo.addEventListener("change", function () {
          const val = titolo.value.trim();
          if (!val) { avviso("Il titolo del compito non può restare vuoto."); titolo.value = t.titolo || ""; return; }
          correggi({ azione: "modifica_task", id: t.id, campo: "titolo", valore: val });
        });
        const critico = el("input", { type: "checkbox", k: "t-critico-" + t.id, id: "t-critico-" + t.id });
        critico.checked = !!t.critico;
        critico.addEventListener("change", function () { correggi({ azione: "modifica_task", id: t.id, campo: "critico", valore: critico.checked }); });
        corpo.appendChild(el("tr", { classe: manca ? "senza-resp" : "" },
          el("td", null, titolo, t.descrizione ? el("span", { classe: "descrizione" }, t.descrizione) : null),
          el("td", null,
            sceltaPersona("t-resp-" + t.id, t.assegnatario_id, "Responsabile di: " + t.titolo, function (pid) {
              correggi({ azione: "modifica_task", id: t.id, campo: "assegnatario_id", valore: pid });
            }),
            manca ? el("div", { classe: "manca" }, "! Manca il responsabile") : null),
          el("td", null,
            sceltaData("t-scad-" + t.id, t.scadenza_iso, "Scadenza di: " + t.titolo, function (d) {
              correggi({ azione: "modifica_task", id: t.id, campo: "scadenza", valore: d });
            }),
            !dataValida(t.scadenza_iso) ? el("div", { classe: "manca" }, "! Senza data") : null),
          el("td", null, el("label", { for: "t-critico-" + t.id, classe: "campo" }, critico, "Critico")),
          el("td", null,
            t.tenuto ? el("span", { classe: "segno grigio" }, "Aggiunto da te") : null,
            t.da_confermare ? el("span", { classe: "segno ambra" }, "Da confermare") : null,
            t.tipo === "email" ? el("span", { classe: "segno blu" }, "Con email") : null),
          el("td", null, el("button", { type: "button", classe: "pericolo piccolo", k: "t-elimina-" + t.id, onclick: function () {
            const domanda = t.tenuto
              ? "Togliere il compito «" + t.titolo + "»? Torna tra le voci da non aggiungere."
              : "Eliminare il compito «" + t.titolo + "»? Porta via anche la sua email.";
            if (window.confirm(domanda)) correggi({ azione: "togli_task", id: t.id });
          } }, "Elimina"))));
      });
      sezT.appendChild(el("div", { classe: "scorre" }, el("table", null,
        el("thead", null, el("tr", null,
          el("th", { scope: "col" }, "Compito"), el("th", { scope: "col" }, "Responsabile"),
          el("th", { scope: "col" }, "Scadenza"), el("th", { scope: "col" }, "Critico"),
          el("th", { scope: "col" }, "Segni"), el("th", { scope: "col" }, el("span", { classe: "secondario" }, "Azioni")))),
        corpo)));
    }
    const nuovoTitolo = el("input", { type: "text", id: "nuovo-compito", k: "nuovo-compito", placeholder: "Titolo del nuovo compito" });
    const formNuovo = el("form", { classe: "azioni" },
      el("label", { for: "nuovo-compito", classe: "secondario" }, "Nuovo compito"),
      el("span", { style: "flex:1 1 18rem" }, nuovoTitolo),
      el("button", { type: "submit" }, "+ Aggiungi compito"));
    formNuovo.addEventListener("submit", function (ev) {
      ev.preventDefault();
      const val = nuovoTitolo.value.trim();
      if (!val) { avviso("Scrivi il titolo del compito da aggiungere."); return; }
      nuovoTitolo.value = "";
      correggi({ azione: "aggiungi_task", titolo: val });
    });
    sezT.appendChild(formNuovo);
    pag.appendChild(sezT);

    // Compiti già aperti di cui si è parlato
    const citati = v.compiti_citati || [];
    if (citati.length) {
      const sez = foglio("Compiti già aperti di cui si è parlato", citati.length + (citati.length === 1 ? " compito" : " compiti"));
      citati.forEach(function (c) {
        const s = el("select", { k: "c-stato-" + c.id, "aria-label": "Nuovo stato di: " + c.titolo },
          el("option", { value: "" }, "Nessun cambio (ora: " + (STATO_TASK[c.stato] || c.stato || "aperto") + ")"),
          el("option", { value: "in_corso" }, "In corso"),
          el("option", { value: "completato" }, "Completato"),
          el("option", { value: "bloccato" }, "Bloccato"));
        s.value = c.aggiornamento || "";
        s.addEventListener("change", function () {
          if (s.value) correggi({ azione: "stato_aggiornamento", id: c.id, stato: s.value });
          else correggi({ azione: "togli_aggiornamento", id: c.id });
        });
        sez.appendChild(riga(c.responsabile || "Da assegnare", el("div", { classe: "campo" }, el("span", { style: "flex:1 1 16rem" }, c.titolo), s)));
      });
      pag.appendChild(sez);
    }

    // Compiti già aperti senza responsabile
    const senza = v.aperti_senza_responsabile || [];
    if (senza.length) {
      const sez = foglio("Compiti già aperti senza responsabile", "assegna persona e data");
      senza.forEach(function (c) {
        const etichetta = c.responsabile
          ? el("span", null, c.responsabile, c.da_confermare ? el("span", { classe: "segno ambra", style: "margin-left:.4rem" }, "Da confermare") : null)
          : el("span", { classe: "manca" }, "! Da assegnare");
        sez.appendChild(riga(etichetta,
          el("div", { classe: "campo" },
            el("span", { style: "flex:1 1 16rem" }, c.titolo),
            sceltaPersona("s-resp-" + c.id, c.assegnatario_id || "", "Responsabile di: " + c.titolo, function (pid) {
              if (pid) correggi({ azione: "riassegna", id: c.id, persona_id: pid });
            }, "Scegli la persona"),
            sceltaData("s-scad-" + c.id, c.scadenza_iso, "Scadenza di: " + c.titolo, function (d) {
              correggi({ azione: "scadenza", id: c.id, valore: d });
            }))));
      });
      pag.appendChild(sez);
    }

    // Rischi
    const rn = v.rischi_nuovi || [];
    const rr = v.rischi_risolti || [];
    const sezR = foglio("Rischi", rn.length + " nuovi · " + rr.length + " risolti");
    if (!rn.length && !rr.length) sezR.appendChild(vuoto("Nessun rischio nuovo o risolto."));
    const possibili = [];
    const visti = new Set();
    [].concat(nuovi, citati, senza).forEach(function (t) {
      if (t && t.id && !visti.has(t.id)) { visti.add(t.id); possibili.push(t); }
    });
    rn.forEach(function (r) {
      const s = el("select", { k: "r-azione-" + r.id, "aria-label": "Azione per il rischio: " + r.descrizione },
        el("option", { value: "" }, "Nessuna azione"));
      possibili.forEach(function (t) { s.appendChild(el("option", { value: t.id }, t.titolo)); });
      if (r.azione_id && !visti.has(r.azione_id)) s.appendChild(el("option", { value: r.azione_id }, r.azione || "Compito già nel piano"));
      s.value = r.azione_id || "";
      s.addEventListener("change", function () { correggi({ azione: "azione_rischio", id: r.id, task_id: s.value }); });
      sezR.appendChild(riga(IMPATTO[r.impatto] || "Rischio nuovo",
        el("div", null, r.descrizione, r.tenuto ? el("span", { classe: "segno grigio", style: "margin-left:.5rem" }, "Aggiunto da te") : null),
        el("div", { classe: "campo", style: "margin-top:.4rem" },
          el("span", { classe: "secondario" }, "Azione:"), s,
          r.azione_id ? null : el("span", { classe: "manca" }, "! Nessuna azione"),
          el("button", { type: "button", classe: "pericolo piccolo", k: "r-elimina-" + r.id, onclick: function () {
            if (window.confirm("Togliere questo rischio dalla proposta?")) correggi({ azione: "togli_rischio", id: r.id });
          } }, "Elimina"))));
    });
    rr.forEach(function (r) {
      sezR.appendChild(riga(el("span", { classe: "segno verde" }, "Risolto"),
        el("div", { classe: "campo" }, el("span", { style: "flex:1 1 16rem" }, r.descrizione),
          el("button", { type: "button", classe: "piccolo", k: "rr-togli-" + r.id, onclick: function () { correggi({ azione: "togli_rischio", id: r.id }); } }, "Non è risolto"))));
    });
    pag.appendChild(sezR);

    // Presenti
    const pres = v.presenti || [];
    if (pres.length) {
      const fs = el("fieldset", { classe: "presenti" }, el("legend", null, "Presenti alla riunione"));
      pres.forEach(function (p) {
        const c = el("input", { type: "checkbox", id: "pres-" + p.id, k: "pres-" + p.id });
        c.checked = !!p.presente;
        c.addEventListener("change", function () { correggi({ azione: "presenza", persona_id: p.id, presente: c.checked }); });
        fs.appendChild(el("label", { for: "pres-" + p.id, classe: "campo" }, c, p.nome + (p.reparto ? " · " + p.reparto : "")));
      });
      pag.appendChild(foglio("Presenti", pres.filter(function (p) { return p.presente; }).length + " su " + pres.length,
        el("p", { classe: "aiuto" }, "Chi ha parlato si deduce dalle parole della trascrizione: correggi se serve."), fs));
    }

    // Semaforo aggiornato
    pag.appendChild(foglio("Semaforo dopo questa riunione", null, semaforo(v.semaforo, "proposta")));

    // Sintesi
    const sezS = foglio("Sintesi", null, el("p", { classe: "testo-lungo" }, v.sintesi || "Nessuna sintesi."));
    if (v.sintesi_superata) {
      sezS.appendChild(el("div", { classe: "riquadro ambra", role: "status" },
        el("p", null, "Compiti o rischi sono cambiati dopo la sintesi: riscrivila prima di approvare."),
        el("button", { type: "button", k: "riscrivi", disabled: S.sintesiInCorso, onclick: riscriviSintesi }, S.sintesiInCorso ? "Sto riscrivendo…" : "Riscrivi la sintesi")));
    }
    pag.appendChild(sezS);

    // Email
    const email = v.email || [];
    const tolte = email.filter(function (e) { return e.tolta; }).length;
    const sezE = foglio("Email preparate", email.length + (email.length === 1 ? " email" : " email") + (tolte ? " · " + tolte + " tolte" : ""));
    if (!email.length) sezE.appendChild(vuoto("Nessuna email preparata."));
    email.forEach(function (e, i) { sezE.appendChild(schedaEmail(e, i)); });
    pag.appendChild(sezE);

    pag.appendChild(el("div", { classe: "azioni fine" },
      el("button", { type: "button", classe: "pericolo", onclick: scartaAnalisi }, "Scarta la riunione"),
      el("button", { type: "button", classe: "primario", onclick: async function () {
        await coda;
        S.passo = 3; S.anteprima = null; S.erroreAnteprima = "";
        window.scrollTo(0, 0);
        await disegna();
        if (S.approvatore) caricaAnteprima();
      } }, "Avanti: Approva e invia")));
    return pag;
  }

  const MANCA_DESTINATARIO = "Manca il destinatario: scegli a chi mandarla, altrimenti non parte.";
  const GRUPPI_INDIRIZZI = [["persona", "Persone della rubrica"], ["cliente", "Clienti VIP"], ["fornitore", "Fornitori"]];

  function indirizzi() { return (S.vista && S.vista.indirizzi) || []; }

  function destinatariDi(e) {
    if (Array.isArray(e.destinatari)) return e.destinatari;
    return (Array.isArray(e.a) ? e.a : []).map(function (x) { return { email: String(x), nome: String(x) }; });
  }

  function scritta(d) {
    return d.nome && d.nome !== d.email ? d.nome + " · " + d.email : d.email;
  }

  function mittente(e) {
    if (e.da) return e.da_nome && e.da_nome !== e.da ? e.da_nome + " · " + e.da : e.da;
    return el("span", { classe: "secondario" }, "Chi approva (lo scegli al passo 3)");
  }

  // Destinatari di un'email di un compito: elenco con la crocetta per togliere, tendina e «Aggiungi».
  function sceltaDestinatari(e, i) {
    const attuali = destinatariDi(e);
    const indirizziAttuali = attuali.map(function (d) { return d.email; });
    const giaScelti = new Set(indirizziAttuali.map(function (x) { return String(x).toLowerCase(); }));
    function manda(elenco) { correggi({ azione: "destinatari_email", chiave: e.chiave, destinatari: elenco }); }

    const elenco = el("ul", { classe: "destinatari", "aria-label": "Destinatari" });
    attuali.forEach(function (d, j) {
      elenco.appendChild(el("li", null,
        el("span", null, scritta(d)),
        el("button", { type: "button", classe: "crocetta", k: "em-x-" + i + "-" + j, "aria-label": "Togli " + (d.nome || d.email) + " dai destinatari", title: "Togli dai destinatari", onclick: function () {
          manda(indirizziAttuali.filter(function (x) { return String(x).toLowerCase() !== String(d.email).toLowerCase(); }));
        } }, "×")));
    });

    const sel = el("select", { k: "em-sel-" + i, "aria-label": "Destinatario da aggiungere: " + (e.oggetto || "email") },
      el("option", { value: "" }, "Scegli a chi mandarla"));
    GRUPPI_INDIRIZZI.forEach(function (g) {
      const voci = indirizzi().filter(function (x) { return x.tipo === g[0] && !giaScelti.has(String(x.email).toLowerCase()); });
      if (!voci.length) return;
      const gruppo = el("optgroup", { label: g[1] });
      voci.forEach(function (x) { gruppo.appendChild(el("option", { value: x.email }, scritta(x))); });
      sel.appendChild(gruppo);
    });
    const aggiungi = el("button", { type: "button", classe: "piccolo", k: "em-agg-" + i, onclick: function () {
      if (!sel.value) { avviso("Scegli prima a chi mandarla."); sel.focus(); return; }
      manda(indirizziAttuali.concat([sel.value]));
    } }, "Aggiungi");

    return el("div", null,
      attuali.length ? elenco : null,
      attuali.length ? null : el("p", { classe: "manca", role: "status" }, "! " + MANCA_DESTINATARIO),
      el("div", { classe: "campo" }, sel, aggiungi));
  }

  function schedaEmail(e, i) {
    const bottone = e.tolta
      ? el("button", { type: "button", classe: "piccolo", k: "em-" + i, onclick: function () { correggi({ azione: "rimetti_email", chiave: e.chiave }); } }, "Rimetti")
      : el("button", { type: "button", classe: "piccolo", k: "em-" + i, onclick: function () { correggi({ azione: "togli_email", chiave: e.chiave }); } }, "Togli");
    const modificabili = e.destinatari_modificabili === true;
    const destinatari = destinatariDi(e);
    let a;
    if (modificabili) a = sceltaDestinatari(e, i);
    else if (destinatari.length) a = destinatari.map(scritta).join(", ");
    else a = el("span", { classe: "manca" }, "! Manca il destinatario: non partirà.");
    return el("article", { classe: "email" + (e.tolta ? " tolta" : "") },
      el("div", { classe: "testa-email" },
        el("span", null, el("span", { classe: "segno blu" }, TIPO_EMAIL[e.tipo] || "Email"), e.tolta ? el("span", { classe: "segno grigio" }, "Tolta: non partirà") : null),
        bottone),
      riga("Da", mittente(e)),
      riga("A", a),
      riga("Oggetto", el("span", { classe: "oggetto" }, e.oggetto || "")),
      riga("Testo", el("pre", { classe: "testo-lungo" }, e.corpo || "")));
  }

  function riscriviSintesi() {
    S.sintesiInCorso = true;
    disegna();
    return inCoda(async function () {
      try {
        S.vista = await api("POST", "/api/proposta/riscrivi-sintesi");
        avviso("Sintesi riscritta.", "ok");
      } catch (e) {
        avviso(e.message);
      }
      S.sintesiInCorso = false;
      await disegna();
    });
  }

  // ── passo 3: approva e invia ───────────────────────────────────────
  async function caricaAnteprima() {
    await coda;
    if (!S.approvatore) { S.anteprima = null; disegna(); return; }
    try {
      S.anteprima = await api("GET", "/api/approva/anteprima?approvatore=" + encodeURIComponent(S.approvatore));
      S.scelte = new Set((S.anteprima.email || []).filter(function (e) { return e.scelta; }).map(function (e) { return e.chiave; }));
      S.erroreAnteprima = "";
    } catch (e) {
      S.anteprima = null;
      S.erroreAnteprima = e.message;
    }
    disegna();
  }

  function vistaApprova() {
    const v = S.vista;
    const pag = el("div");

    const sel = sceltaPersona("approvatore", S.approvatore, "Chi approva", function (pid) {
      S.approvatore = pid; S.anteprima = null; S.erroreAnteprima = "";
      caricaAnteprima();
    }, "Scegli chi approva");
    sel.id = "f-approvatore";
    const nota = el("textarea", { id: "f-nota", k: "nota", rows: "3", "aria-describedby": "f-nota-aiuto" });
    nota.value = v.nota || (v.semaforo && v.semaforo.nota) || "";
    nota.addEventListener("change", function () {
      correggi({ azione: "nota", testo: nota.value }).then(function () { if (S.approvatore) caricaAnteprima(); });
    });
    pag.appendChild(foglio("Approvazione", "solo una persona approva: gli agenti non salvano e non inviano",
      riga(el("label", { for: "f-approvatore" }, "Chi approva"), sel),
      riga(el("label", { for: "f-nota" }, "Nota per la direzione"), nota,
        el("p", { classe: "aiuto", id: "f-nota-aiuto" }, "Facoltativa. Compare nell'email sullo stato del piano."))));

    const agg = (v.compiti_citati || []).filter(function (c) { return c.aggiornamento; }).length;
    const daAss = (v.compiti_nuovi || []).filter(function (t) { return !persone().some(function (p) { return p.id === t.assegnatario_id; }); }).length;
    pag.appendChild(foglio("Cosa cambierà nel piano", null,
      riga("Compiti nuovi", String((v.compiti_nuovi || []).length) + (daAss ? " (" + daAss + " senza responsabile)" : "")),
      riga("Compiti aggiornati", String(agg)),
      riga("Rischi nuovi", String((v.rischi_nuovi || []).length)),
      riga("Rischi risolti", String((v.rischi_risolti || []).length)),
      riga("Semaforo", semaforo(v.semaforo, "approva"))));

    const sezE = foglio("Email che partiranno", "anteprima esatta");
    if (!S.approvatore) sezE.appendChild(vuoto("Scegli chi approva per vedere le email esatte."));
    else if (S.erroreAnteprima) {
      sezE.appendChild(el("div", { classe: "riquadro rosso", role: "alert" }, el("p", null, S.erroreAnteprima),
        el("button", { type: "button", onclick: function () { S.passo = 2; disegna(); } }, "Torna a Rivedi")));
    } else if (!S.anteprima) sezE.appendChild(el("div", { classe: "attesa" }, el("span", { classe: "punto", "aria-hidden": "true" }), "Preparo l'anteprima…"));
    else {
      const elenco = S.anteprima.email || [];
      if (!elenco.length) sezE.appendChild(vuoto("Nessuna email da inviare."));
      elenco.forEach(function (e, i) {
        const c = el("input", { type: "checkbox", id: "invia-" + i, k: "invia-" + i });
        c.checked = S.scelte.has(e.chiave);
        c.addEventListener("change", function () {
          if (c.checked) S.scelte.add(e.chiave); else S.scelte.delete(e.chiave);
          disegna();
        });
        const a = Array.isArray(e.a) ? e.a.join(", ") : String(e.a || "");
        sezE.appendChild(el("article", { classe: "email" + (c.checked ? "" : " tolta") },
          el("div", { classe: "testa-email" },
            el("span", { classe: "segno blu" }, TIPO_EMAIL[e.tipo] || "Email"),
            el("label", { for: "invia-" + i, classe: "campo" }, c, "Invia")),
          riga("Da", e.da || ""),
          riga("A", a),
          riga("Oggetto", el("span", { classe: "oggetto" }, e.oggetto || "")),
          riga("Testo", el("pre", { classe: "testo-lungo" }, e.corpo || ""))));
      });
    }
    pag.appendChild(sezE);

    const quante = S.anteprima ? S.scelte.size : 0;
    pag.appendChild(el("div", { classe: "fascia", role: "group", "aria-label": "Visto" },
      el("div", { classe: "tenue" }, "Approvato da"),
      el("div", { classe: "forte" }, S.approvatore ? nomePersona(S.approvatore) : "nessuno ancora"),
      el("div", { classe: "tenue" }, "Partiranno"),
      el("div", { classe: "forte" }, quante === 1 ? "1 email" : quante + " email"),
      el("div", { classe: "tenue" }, "Posta"),
      el("div", null, S.stato && S.stato.mailpit ? "verso Mailpit (nessuna email vera)" : "Mailpit spento: le email finiscono nella cartella outbox")));

    const conferma = el("button", { type: "button", classe: "primario", disabled: !S.anteprima || S.occupato, onclick: confermaInvia }, S.occupato ? "Invio in corso…" : "Conferma e invia");
    pag.appendChild(el("div", { classe: "azioni fine" },
      el("button", { type: "button", onclick: function () { S.passo = 2; window.scrollTo(0, 0); disegna(); } }, "← Torna a Rivedi"),
      el("span", { classe: "azioni", style: "margin:0" },
        el("button", { type: "button", onclick: salvaRisultati }, "Salva risultati"),
        conferma)));
    return pag;
  }

  async function salvaRisultati() {
    await coda;
    try {
      await api("POST", "/api/paracadute");
      avviso("Risultati salvati: potrai riprenderli con «Carica risultati salvati».", "ok");
    } catch (e) {
      avviso(e.message);
    }
  }

  async function confermaInvia() {
    await coda;
    if (!S.anteprima || S.occupato) return;
    S.occupato = true;
    disegna();
    try {
      const esito = await api("POST", "/api/approva", {
        approvatore: S.approvatore,
        impronta: S.anteprima.impronta,
        scelte: Array.from(S.scelte),
        nota: (S.vista && S.vista.nota) || ""
      });
      S.esito = esito || {};
      S.vista = null; S.anteprima = null; S.erroreAnteprima = ""; S.passo = 1; S.approvatore = "";
      avviso("");
      window.scrollTo(0, 0);
    } catch (e) {
      avviso(e.message);
      if (e.stato === 409) { S.occupato = false; await caricaAnteprima(); }
    }
    S.occupato = false;
    await aggiornaStato();
    disegna();
  }

  function vistaEsito() {
    const x = S.esito || {};
    const avvisi = Array.isArray(x.avvisi) ? x.avvisi : [];
    const pag = el("div");
    const fallite = conta(x.fallite);
    pag.appendChild(el("div", { classe: "fascia", role: "status" },
      el("div", { classe: "tenue" }, "Fatto"),
      el("div", { classe: "forte" }, "Piano aggiornato e verbale salvato.")));
    const sez = foglio("Esito dell'invio", null,
      riga("Inviate", String(conta(x.inviate))),
      riga("In outbox", String(conta(x.in_outbox)) + (conta(x.in_outbox) ? " (Mailpit era spento: file .eml nella cartella outbox)" : "")),
      riga("Non partite", fallite ? el("span", { classe: "manca" }, "! " + fallite) : "0"));
    if (avvisi.length) {
      const ul = el("ul", { classe: "elenco-semplice" });
      avvisi.forEach(function (a) { ul.appendChild(el("li", null, testoDi(a))); });
      sez.appendChild(el("div", { classe: "riquadro " + (fallite ? "rosso" : "ambra") }, el("p", null, "Avvisi"), ul));
    }
    pag.appendChild(sez);
    pag.appendChild(foglio("Messaggio per il gruppo WhatsApp", "copialo e incollalo", bloccoWhatsapp(x.whatsapp, "esito")));
    pag.appendChild(el("div", { classe: "azioni" },
      el("a", { classe: "bottone primario", href: "/api/piano.csv", download: "piano.csv" }, "Scarica il piano per Excel"),
      el("a", { classe: "bottone", href: "#/panoramica" }, "Vai alla panoramica"),
      el("button", { type: "button", onclick: function () { S.esito = null; S.passo = 1; avviso(""); disegna(); } }, "Nuova riunione")));
    return pag;
  }

  // ── Riunioni ───────────────────────────────────────────────────────
  async function paginaRiunioni() {
    const elenco = await api("GET", "/api/riunioni");
    const pag = el("div", null, el("h1", { tabindex: "-1" }, "Riunioni approvate"));
    if (!elenco || !elenco.length) { pag.appendChild(vuoto("Nessuna riunione approvata finora.")); return pag; }
    const corpo = el("tbody");
    elenco.forEach(function (r) {
      corpo.appendChild(el("tr", null,
        el("td", null, el("a", { href: "#/riunioni/" + encodeURIComponent(r.id) }, "Riunione del " + aVideo(r.data))),
        el("td", null, testoDi(r.semaforo && r.semaforo.etichetta ? r.semaforo.etichetta : r.semaforo)),
        el("td", null, r.approvato_da || "")));
    });
    pag.appendChild(el("div", { classe: "foglio scorre" }, el("table", null,
      el("thead", null, el("tr", null, el("th", { scope: "col" }, "Riunione"), el("th", { scope: "col" }, "Semaforo"), el("th", { scope: "col" }, "Approvata da"))),
      corpo)));
    return pag;
  }

  async function paginaRiunione(id) {
    const r = await api("GET", "/api/riunioni/" + encodeURIComponent(id));
    const pag = el("div");
    pag.appendChild(el("p", null, el("a", { href: "#/riunioni" }, "← Tutte le riunioni")));
    pag.appendChild(el("h1", { tabindex: "-1" }, "Riunione del " + aVideo(r.data)));
    if (r.approvato_da) pag.appendChild(el("p", { classe: "secondario" }, "Approvata da " + r.approvato_da));
    const sem = typeof r.semaforo === "object" ? r.semaforo : { etichetta: testoDi(r.semaforo) };
    pag.appendChild(foglio("Semaforo", null, semaforo(sem, "riunione")));
    const vb = r.verbale || {};
    const sezV = foglio("Verbale", null);
    sezV.appendChild(riga("Sintesi", el("p", { classe: "testo-lungo" }, vb.sintesi || "Nessuna sintesi.")));
    [["partecipanti", "Partecipanti"], ["decisioni", "Decisioni"], ["task", "Compiti"], ["rischi", "Rischi"], ["domande_aperte", "Domande aperte"]].forEach(function (c) {
      const voci = Array.isArray(vb[c[0]]) ? vb[c[0]] : [];
      if (!voci.length) { sezV.appendChild(riga(c[1], el("span", { classe: "secondario" }, "Nessuna voce"))); return; }
      const ul = el("ul", { classe: "elenco-semplice" });
      voci.forEach(function (x) { ul.appendChild(el("li", null, testoDi(x))); });
      sezV.appendChild(riga(c[1], ul));
    });
    pag.appendChild(sezV);
    if (r.whatsapp) pag.appendChild(foglio("Messaggio per WhatsApp", null, bloccoWhatsapp(r.whatsapp, "riunione")));
    return pag;
  }

  // ── Rubrica ────────────────────────────────────────────────────────
  async function paginaRubrica() {
    const elenco = await api("GET", "/api/rubrica");
    const pag = el("div", null, el("h1", { tabindex: "-1" }, "Rubrica"));
    if (!elenco || !elenco.length) { pag.appendChild(vuoto("La rubrica è vuota.")); return pag; }
    const schede = el("div", { classe: "schede" });
    elenco.forEach(function (p) {
      schede.appendChild(el("article", { classe: "scheda" },
        el("h2", null, ((p.nome || "") + " " + (p.cognome || "")).trim()),
        el("p", { classe: "secondario" }, p.ruolo || "Ruolo non indicato"),
        el("p", null, p.email || "")));
    });
    pag.appendChild(schede);
    return pag;
  }

  // ── avvio ──────────────────────────────────────────────────────────
  if (!location.hash) history.replaceState(null, "", "#/panoramica");
  aggiornaStato().then(disegna);
})();
