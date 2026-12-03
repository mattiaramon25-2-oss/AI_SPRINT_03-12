"""Contratti dei dati (Pydantic). L'ordine dei campi è l'ordine in cui il modello li genera."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

NON_IDENTIFICATO = "non_identificato"
SI = "sì"  # valore "vero" nelle colonne critico / da_confermare dei CSV

# Colonne dei CSV (ordine dei file).
COLONNE_TASK = ["id", "titolo", "descrizione", "assegnatario_id", "scadenza", "stato", "tipo",
                "citazione", "riunione_origine", "aggiornato_il", "approvato_da", "critico",
                "da_confermare"]
COLONNE_RISCHI = ["id", "descrizione", "impatto", "stato", "citazione", "riunione_origine",
                  "aggiornato_il", "azione_id"]
COLONNE_RUBRICA = ["id", "nome", "cognome", "ruolo", "email"]
COLONNE_FORNITORI = ["id", "nome", "fornisce", "email", "referente_id"]
COLONNE_CLIENTI = ["id", "nome", "cognome", "azienda", "email"]


def _tutti_richiesti(schema: dict, cls) -> None:
    """Nello schema JSON ogni campo è obbligatorio (anche quelli con un valore predefinito
    in Python): il modello deve scriverli tutti, e lo "strict" di OpenAI lo richiede."""
    if "properties" in schema:
        schema["required"] = list(schema["properties"])


class SchemaModello(BaseModel):
    """Base degli schemi che vanno AL MODELLO: solo tipi semplici (str, bool, Literal, list,
    Optional), nessun vincolo numerico o regex; tutti i campi richiesti nello schema JSON."""
    model_config = ConfigDict(json_schema_extra=_tutti_richiesti)


# ── trascrizione ───────────────────────────────────────────────────────
class Segmento(BaseModel):
    n: int
    inizio: float
    fine: float
    testo: str


class Trascrizione(BaseModel):
    segmenti: list[Segmento] = Field(default_factory=list)
    testo_completo: str = ""
    durata_s: float = 0.0


# ── analisi (schema del modello: task, rischi, decisioni, domande, interlocutori) ──
class Interlocutore(SchemaModello):
    segmento: int
    persona_id: str
    motivo: str = ""


class TaskEstratto(SchemaModello):
    titolo: str
    descrizione: str = ""
    assegnatario_id: str = NON_IDENTIFICATO
    scadenza: Optional[str] = None
    tipo: Literal["email", "attivita"] = "attivita"
    citazione: str = ""
    critico: bool = False


class RischioEstratto(SchemaModello):
    descrizione: str
    impatto: Literal["alto", "medio", "basso"]
    citazione: str = ""


class Decisione(SchemaModello):
    testo: str
    citazione: str = ""


class DomandaAperta(SchemaModello):
    domanda: str
    responsabile_id: Optional[str] = None
    citazione: str = ""


class Analisi(SchemaModello):
    task: list[TaskEstratto] = Field(default_factory=list)
    rischi: list[RischioEstratto] = Field(default_factory=list)
    decisioni: list[Decisione] = Field(default_factory=list)
    domande_aperte: list[DomandaAperta] = Field(default_factory=list)
    interlocutori: list[Interlocutore] = Field(default_factory=list)


# ── project manager ────────────────────────────────────────────────────
class AggiornamentoTask(SchemaModello):
    id: str
    stato: Literal["in_corso", "completato", "bloccato"]
    scadenza: Optional[str] = None
    nota: str = ""
    citazione: str = ""


class RischioRisolto(SchemaModello):
    id: str
    citazione: str = ""


class AggiornamentiPM(SchemaModello):
    """Schema della chiamata al modello del Project Manager."""
    aggiornamenti: list[AggiornamentoTask] = Field(default_factory=list)
    rischi_risolti: list[RischioRisolto] = Field(default_factory=list)


# ── righe del gestionale (task.csv, rischi.csv) ────────────────────────
class Task(BaseModel):
    id: str
    titolo: str
    descrizione: str = ""
    assegnatario_id: str = NON_IDENTIFICATO
    scadenza: str = ""          # AAAA-MM-GG o vuota
    stato: str = "aperto"       # aperto | in_corso | completato | bloccato
    tipo: str = "attivita"      # email | attivita
    citazione: str = ""
    riunione_origine: str = ""
    aggiornato_il: str = ""
    approvato_da: str = ""
    critico: bool = False
    da_confermare: bool = False


class Rischio(BaseModel):
    id: str
    descrizione: str
    impatto: str = "medio"      # alto | medio | basso
    stato: str = "aperto"       # aperto | risolto
    citazione: str = ""
    riunione_origine: str = ""
    aggiornato_il: str = ""
    azione_id: str = ""


class Accantonato(BaseModel):
    """Voce messa da parte dagli agenti: decide una persona al passo ②."""
    id: str                                           # A1, A2, …
    tipo: Literal["task", "rischio", "frase", "presenza"]
    titolo: str
    motivo: str                                       # in parole chiare
    compito_esistente: str = ""                       # id del compito/rischio già aperto, se c'è
    riga: dict = Field(default_factory=dict)          # riga pronta da aggiungere con "tieni"
    decisione: Literal["", "togli", "tieni"] = ""


class Modifiche(BaseModel):
    task_nuovi: list[Task] = Field(default_factory=list)
    aggiornamenti: list[AggiornamentoTask] = Field(default_factory=list)
    rischi_nuovi: list[Rischio] = Field(default_factory=list)
    rischi_risolti: list[RischioRisolto] = Field(default_factory=list)
    task_citati: list[str] = Field(default_factory=list)
    confermati: list[str] = Field(default_factory=list)
    riassegnati: dict[str, str] = Field(default_factory=dict)   # id task → persona
    scadenze: dict[str, str] = Field(default_factory=dict)      # id task → data messa a mano
    accantonati: list[Accantonato] = Field(default_factory=list)


# ── uscite ─────────────────────────────────────────────────────────────
class BozzaEmail(BaseModel):
    rif_id: str = ""                 # id del task/rischio/riunione di riferimento
    tipo: str = "task"               # task | invito | sollecito | stato | verbale
    destinatari: list[str] = Field(default_factory=list)
    oggetto: str = ""
    corpo: str = ""
    mittente: Optional[str] = None   # mittente fisso (email), facoltativo
    # True quando una persona ha scelto i destinatari al passo ② (revisione, azione
    # "destinatari_email"): valgono così come sono, anche vuoti (allora l'email non parte)
    destinatari_scelti: bool = False

    @property
    def id_riferimento(self) -> str:
        """Nome alternativo di rif_id (sola lettura)."""
        return self.rif_id

    @property
    def mittente_fisso(self) -> Optional[str]:
        """Nome alternativo di mittente: email del mittente fisso, se c'è (sola lettura)."""
        return self.mittente


class RispostaEmail(SchemaModello):
    """Schema della chiamata al modello dei Contenuti."""
    oggetto: str
    corpo: str


class RispostaSintesi(SchemaModello):
    """Schema della chiamata al modello del Riassunto."""
    sintesi: str


class Readiness(BaseModel):
    livello: Literal["PRONTO", "A_RISCHIO", "NON_PRONTO"]
    motivi: list[str] = Field(default_factory=list)
    nota: str = ""
    punteggio: Optional[int] = None  # solo per leggere verbali vecchi


class Verbale(BaseModel):
    sintesi: str = ""
    partecipanti: list[str] = Field(default_factory=list)
    decisioni: list[str] = Field(default_factory=list)
    task: list[str] = Field(default_factory=list)
    rischi: list[str] = Field(default_factory=list)
    domande_aperte: list[str] = Field(default_factory=list)


class Proposta(BaseModel):
    id_riunione: str
    data: str                                   # AAAA-MM-GG
    ora: str = ""
    trascrizione: Optional[Trascrizione] = None
    analisi: Analisi = Field(default_factory=Analisi)
    modifiche: Modifiche = Field(default_factory=Modifiche)
    bozze: list[BozzaEmail] = Field(default_factory=list)
    semaforo: Optional[Readiness] = None
    verbale: Verbale = Field(default_factory=Verbale)
    da_verificare: list[str] = Field(default_factory=list)
    tempi: dict[str, float] = Field(default_factory=dict)
    presenti: list[str] = Field(default_factory=list)       # id rubrica, corretti da una persona
    base_sintesi: list[str] = Field(default_factory=list)   # righe su cui è scritta la sintesi
    calendario_id: Optional[str] = None
    # email tolte al passo ②: chiavi di revisione.chiave_email, "tipo:rif_id|dest1,dest2"
    # (indirizzi in minuscolo, in ordine); la chiave di una bozza toglie anche i suoi inviti
    email_tolte: list[str] = Field(default_factory=list)


# ── anagrafiche ────────────────────────────────────────────────────────
class Persona(BaseModel):
    id: str
    nome: str
    cognome: str
    ruolo: str = ""
    email: str = ""

    @property
    def nome_completo(self) -> str:
        return f"{self.nome} {self.cognome}".strip()


class Fornitore(BaseModel):
    id: str
    nome: str
    fornisce: str = ""
    email: str = ""
    referente_id: str = ""


class ClienteVip(BaseModel):
    id: str
    nome: str
    cognome: str
    azienda: str = ""
    email: str = ""


class Progetto(BaseModel):
    nome_evento: str
    data_evento: str
    luogo: str = ""


# ── nomi alternativi (stessa classe; valgono entrambi) ─────────────────
VoceAccantonata = Accantonato
BozzaTesto = RispostaEmail
Sintesi = RispostaSintesi
RigaTask = Task
RigaRischio = Rischio
Evento = Progetto
