"""IPMA Level D Lerntrainer – offline desktop app with optional LAN progress room."""
import hashlib, json, random, re, secrets, socket, socketserver, sys, threading, time, webbrowser, urllib.request, urllib.error
from datetime import datetime
from pathlib import Path
from navigator import toggle_bookmark, is_bookmarked
from navigator import NavigatorMixin
import pm_katalog
try:
    import tkinter as tk
    from tkinter import ttk, messagebox, simpledialog
except ImportError:
    tk = None
    ttk = messagebox = simpledialog = None

APP_TITLE = "IPMA Level D – Lerntrainer"
BG, PANEL, PANEL2, FG, MUTED, BLUE, GREEN, RED, LINE = "#1b1e20", "#111213", "#252932", "#f2f3f5", "#a3a8b0", "#83aaff", "#61d6a7", "#ff7777", "#44484d"
PASS_PERCENT, EXAM_COUNT, EXAM_SECONDS = 55, 60, 90 * 60
DATA_DIR = Path.home() / ".ipma_trainer"
_FALLBACK_DATA_DIR = Path(__import__("tempfile").gettempdir()) / "ipma_trainer"
DEFAULT_RELAY_URL = ""  # Online-Funktionen erst nach eigener Relay-URL-Konfiguration

# Anzeige-Gruppierung der 14 verbleibenden IPMA-Kompetenzelemente. Nur die Anzeige ändert sich:
# q["topic"] (interne Schlüssel, Gruppencode-Seed, Fortschritt) bleibt unverändert.
TOPIC_GROUPS = [
    ('4.3', 'Perspective', 'Kontext-Kompetenzen', '#83aaff', [(1, 'Strategie', 'Strategie'), (2, 'Governance, Strukturen & Prozesse', 'Governance Strukturen Prozesse'), (4, 'Macht & Interessen', 'Macht Interessen')]),
    ('4.4', 'People', 'Persönliche & soziale Kompetenzen', '#b48cff', [(3, 'Persönliche Kommunikation', 'Persönliche Kommunikation')]),
    ('4.5', 'Practice', 'Technische Kompetenzen', '#61d6a7', [(1, 'Projektdesign', 'Projektdesign'), (2, 'Anforderungen & Ziele', 'Anforderungen Ziele'), (3, 'Leistungsumfang & Lieferobjekte', 'Leistungsumfang Lieferobjekte'), (4, 'Ablauf & Termine', 'Ablauf Termine'), (5, 'Organisation, Information & Dokumentation', 'Organisation Information Dokumentation'), (7, 'Kosten & Finanzen', 'Kosten Finanzierung'), (8, 'Ressourcen', 'Ressourcen'), (10, 'Planung & Steuerung', 'Planung Steuerung'), (11, 'Chancen & Risiken', 'Chancen Risiken'), (12, 'Stakeholder', 'Stakeholder')]),
]
ALL_TOPICS = "Alle Themen"

def display_topic(internal):
    """Anzeigename wie '4.5 8. Ressourcen'; unbekannte Themen bleiben unverändert."""
    for code, _, _, _, items in TOPIC_GROUPS:
        for num, title, key in items:
            if key == internal: return f"{code} {num}. {title}"
    return internal

def topic_group_key(code): return "group:" + code

def topics_for_selection(selection):
    """None = alle Themen; sonst Menge interner Themenschlüssel (Einzelthema oder ganze Gruppe)."""
    if not selection or selection == ALL_TOPICS: return None
    if selection.startswith("group:"):
        code = selection[len("group:"):]
        return {key for c, _, _, _, items in TOPIC_GROUPS if c == code for _, _, key in items}
    return {selection}

def topic_button_text(selection):
    if not selection or selection == ALL_TOPICS: return "Thema: Alle Themen  ▾"
    if selection.startswith("group:"):
        code = selection[len("group:"):]
        group = next(g for g in TOPIC_GROUPS if g[0] == code)
        return f"Gruppe {code} {group[1]}  ▾"
    return f"Thema: {display_topic(selection)}  ▾"


def resource_path(name):
    """Resolve bundled resources in source, PyInstaller onedir and onefile runs."""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None) or Path(sys.executable).resolve().parent
    else:
        base = getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent
    return Path(base) / name


def _writable_data_dir():
    """Create a writable profile directory; fall back to temp if the profile is locked."""
    global DATA_DIR
    for candidate in (Path(DATA_DIR), _FALLBACK_DATA_DIR):
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            DATA_DIR = candidate
            return candidate
        except OSError:
            continue
    return Path(DATA_DIR)


def _write_startup_log(details):
    """Write launch details to the profile, falling back to the temp directory."""
    for directory in (Path.home() / ".ipma_trainer", _FALLBACK_DATA_DIR):
        try:
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / "error.log"
            with path.open("a", encoding="utf-8") as log:
                log.write("\n--- Startfehler ---\n" + details + "\n")
            return path
        except OSError:
            continue
    return Path(__import__("tempfile").gettempdir()) / "ipma_trainer_error.log"


def report_startup_error(exc):
    """Log fatal launch errors and show a GUI alert, without relying on stdout."""
    import traceback
    details = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    log_path = _write_startup_log(details)
    try:
        if messagebox is not None:
            messagebox.showerror("IPMA Lerntrainer – Startfehler", f"Die Anwendung konnte nicht gestartet werden.\n\n{exc}\n\nDetails: {log_path}")
    except Exception:
        pass


def load_questions(path=None):
    html = Path(path or resource_path("index.html")).read_text(encoding="utf-8")
    match = re.search(r'<script\s+id="question-bank"\s+type="application/json"[^>]*>(.*?)</script>', html, re.S | re.I)
    if not match: raise ValueError("In index.html wurde keine eingebettete Fragenbank gefunden.")
    bank = json.loads(match.group(1))
    if not isinstance(bank, list) or not bank: raise ValueError("Die Fragenbank ist leer oder ungültig.")
    for q in bank:
        if not all(k in q for k in ("id", "topic", "question", "type")): raise ValueError("Ungültiger Fragensatz")
    return bank


def answer_count_label(question):
    """Liefert für MC-Fragen die gut lesbare Zahl der auszuwählenden Antworten."""
    if question.get("type") != "multiple_choice":
        return ""
    count = len(question.get("correct_answers", []))
    noun = "Antwort" if count == 1 else "Antworten"
    return f"Wähle {count} {noun}"


def make_answer_count_badge(parent):
    """Erzeugt das auffällige MC-Antwortanzahl-Badge (auch isoliert testbar)."""
    return tk.Label(parent, text="", bg="#c62828", fg="#ffffff",
                    font=("Segoe UI", 11, "bold"), padx=10, pady=6)


CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # ohne 0/O/1/I/L
CODE_LENGTH = 5


def normalize_code(code):
    """Normalisiert Leerzeichen/Bindestriche und validiert den kurzen Gruppencode."""
    normalized = re.sub(r"[\s-]+", "", str(code)).upper()
    if len(normalized) != CODE_LENGTH:
        raise ValueError("Der Lerncode muss genau 5 Zeichen lang sein.")
    invalid = sorted(set(normalized) - set(CODE_ALPHABET))
    if invalid:
        raise ValueError("Ungültige Zeichen im Lerncode. Erlaubt sind Großbuchstaben ohne I/L/O und Ziffern 2–9.")
    return normalized


def generate_code():
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def code_from_seed(seed):
    """Deterministische 5-Zeichen-Darstellung für Tests/API-Eingaben."""
    if isinstance(seed, str) and len(re.sub(r"[\s-]+", "", seed)) == CODE_LENGTH:
        try:
            return normalize_code(seed)
        except ValueError:
            pass
    digest = hashlib.sha256(str(seed).encode("utf-8")).digest()
    value = int.from_bytes(digest[:8], "big") % (len(CODE_ALPHABET) ** CODE_LENGTH)
    chars = []
    for _ in range(CODE_LENGTH):
        value, digit = divmod(value, len(CODE_ALPHABET))
        chars.append(CODE_ALPHABET[digit])
    return "".join(reversed(chars))


def seeded_questions(bank, seed, count=60):
    """Versionsstabile, gewichtungsfreie Permutation auf stabil nach ID sortierter Fragenbank."""
    code = code_from_seed(seed)
    ordered = sorted(enumerate(bank), key=lambda pair: (str(pair[1]["id"]), json.dumps(pair[1], sort_keys=True, ensure_ascii=False)))
    out = [index for index, _ in ordered]
    # Eigener Mulberry32-kompatibler PRNG (explizite 32-Bit-Arithmetik), stabil zwischen Python/JS.
    state = 0
    for char in code:
        state = state * len(CODE_ALPHABET) + CODE_ALPHABET.index(char)
    def next_random():
        nonlocal state
        state = (state + 0x6D2B79F5) & 0xFFFFFFFF
        t = state
        t = ((t ^ (t >> 15)) * (t | 1)) & 0xFFFFFFFF
        t ^= (t + (((t ^ (t >> 7)) * (t | 61)) & 0xFFFFFFFF)) & 0xFFFFFFFF
        t &= 0xFFFFFFFF
        t ^= t >> 14
        return (t & 0xFFFFFFFF) / 4294967296
    for i in range(len(out) - 1, 0, -1):
        j = int(next_random() * (i + 1))
        out[i], out[j] = out[j], out[i]
    return out[:min(count, len(out))]


def weighted_learning_questions(bank, seed, weak_question_ids=(), candidates=None, count=60):
    """Deterministic, weak-question-weighted sample; honors an optional filter."""
    code=code_from_seed(seed)
    eligible=list(range(len(bank))) if candidates is None else list(candidates)
    # Random is explicitly seeded from the normalized code; sampling is without replacement.
    rng=random.Random(int.from_bytes(hashlib.sha256(code.encode("ascii")).digest()[:8],"big"))
    weak=set(weak_question_ids); chosen=[]; target=min(count,len(eligible))
    while eligible and len(chosen)<target:
        weights=[4 if bank[i]["id"] in weak else 1 for i in eligible]
        index=rng.choices(range(len(eligible)),weights=weights,k=1)[0]
        chosen.append(eligible.pop(index))
    return chosen


def exam_score(correct, total):
    pct = (100.0 * correct / total) if total else 0.0
    return {"correct": correct, "total": total, "percent": pct, "passed": pct >= PASS_PERCENT}


def encode_code(payload):
    """Erzeugt ausschließlich den kurzen Code; Filter/Fragen-IDs werden nicht serialisiert."""
    seed = payload.get("seed") if isinstance(payload, dict) else payload
    return code_from_seed(seed if seed is not None else generate_code())


def decode_code(code):
    code = normalize_code(code)
    return {"v": 2, "mode": "learn", "seed": code}


def weak_ids(history, valid_question_ids=None):
    """IDs falsch beantworteter aktiver Fragen; veraltete Bank-IDs werden ignoriert."""
    valid = None if valid_question_ids is None else set(valid_question_ids)
    result=[]
    for qid, attempts in history.items():
        if valid is not None and qid not in valid: continue
        recent=attempts[-3:]; wrong=sum(not bool(x) for x in recent); right=len(recent)-wrong
        if wrong >= 1 and wrong >= right: result.append(qid)
    return result


def user_store():
    return _writable_data_dir() / "progress.json"


def read_store(path=None):
    p=Path(path) if path else user_store()
    if not p.exists(): return {"weak": {}, "sessions": []}
    try:
        obj=json.loads(p.read_text(encoding="utf8"))
        if not isinstance(obj, dict): raise ValueError()
        obj.setdefault("weak", {}); obj.setdefault("sessions", []); obj.setdefault("bookmarks", [])
        return obj
    except (json.JSONDecodeError, OSError, ValueError): return {"weak": {}, "sessions": []}


def write_store(data, path=None):
    p=Path(path) if path else user_store(); p.parent.mkdir(parents=True, exist_ok=True)
    tmp=p.with_suffix(".tmp"); tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8"); tmp.replace(p)


def record_answer(question_id, correct, path=None):
    data=read_store(path); hist=data["weak"].setdefault(question_id, []); hist.append(bool(correct)); data["weak"][question_id]=hist[-20:]; write_store(data,path)


def record_session(mode, total, correct_total, path=None):
    data=read_store(path); data["sessions"].append({"date":datetime.now().isoformat(timespec="minutes"),"mode":mode,"total":int(total),"correct":int(correct_total),"percent":round(100*correct_total/total) if total else 0}); data["sessions"]=data["sessions"][-500:]; write_store(data,path)


def save_result(question_id, correct, mode, total, correct_total, path=None):
    """Convenience helper used by tests/importers: one answer plus one session."""
    record_answer(question_id, correct, path); record_session(mode, total, correct_total, path)


def pm_progress_path():
    """Eigene Datei für den Fragenkatalog; Hauptbank-Fortschritt bleibt unangetastet."""
    return _writable_data_dir() / "pm_progress.json"


def load_pm_progress():
    path=pm_progress_path()
    try:
        obj=json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj,dict) and isinstance(obj.get("responses",{}),dict) else {"responses":{},"sessions":[]}
    except (OSError,json.JSONDecodeError):
        return {"responses":{},"sessions":[]}


def save_pm_progress(responses, sessions=None):
    path=pm_progress_path(); path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"responses":responses,"sessions":sessions or []},ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(path)


class RelayClient:
    """Tk-freier HTTP-Client. Methoden eignen sich für Hintergrundthreads und Tests."""
    def __init__(self, base_url, timeout=65):
        self.base_url = str(base_url).strip().rstrip("/")
        if not self.base_url.startswith(("http://", "https://")):
            raise ValueError("Server-URL muss mit http:// oder https:// beginnen.")
        self.timeout = timeout

    def request(self, method, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.base_url + path, data=data, method=method, headers={"Content-Type":"application/json", "User-Agent":"IPMA-Lerntrainer/1"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                result = json.loads(response.read(1024 * 1024).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try: detail = json.loads(exc.read(8192).decode("utf-8")).get("error", str(exc))
            except Exception: detail = str(exc)
            raise ValueError(detail) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ConnectionError("Relay nicht erreichbar. Bei Free-Tier-Cold-Start bitte 30–60 Sekunden warten und erneut versuchen. " + str(exc)) from exc
        if isinstance(result, dict) and result.get("error"):
            raise ValueError(result["error"])
        return result

    def create_room(self): return self.request("POST", "/api/rooms", {})
    def join_room(self, code, name): return self.request("POST", "/api/join", {"code":code, "name":name})
    def progress(self, code, token, answered, correct): return self.request("POST", "/api/progress", {"code":code, "token":token, "answered":answered, "correct":correct})
    def participants(self, code): return self.request("GET", "/api/rooms/" + normalize_code(code))


class RoomHandler(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            request=json.loads(self.rfile.readline(65536)); srv=self.server
            if request.get("key") != srv.room_key: response={"error":"Ungültiger Raumcode"}
            elif request.get("action")=="join":
                name=str(request.get("name") or "Teilnehmer")[:32]; srv.lock.acquire()
                try: srv.members.setdefault(name,{"answered":0,"correct":0,"updated":time.time()})
                finally: srv.lock.release()
                response={"ok":True,"members":srv.snapshot()}
            elif request.get("action")=="progress":
                name=str(request.get("name") or "Teilnehmer")[:32]; answered=max(0,int(request.get("answered",0))); correct=max(0,min(answered,int(request.get("correct",0))))
                srv.lock.acquire()
                try: srv.members[name]={"answered":answered,"correct":correct,"updated":time.time()}; response={"ok":True,"members":srv.snapshot()}
                finally: srv.lock.release()
            elif request.get("action")=="get": response={"members":srv.snapshot()}
            else: response={"error":"Unbekannte Aktion"}
            self.wfile.write((json.dumps(response,ensure_ascii=False)+"\n").encode())
        except Exception as exc:
            try: self.wfile.write((json.dumps({"error":str(exc)})+"\n").encode())
            except Exception: pass


class RoomServer(socketserver.ThreadingTCPServer):
    allow_reuse_address=True; daemon_threads=True
    def __init__(self, address, key):
        super().__init__(address,RoomHandler); self.room_key=key; self.members={}; self.lock=threading.RLock()
    def snapshot(self):
        with self.lock: return [{"name":n,**v} for n,v in sorted(self.members.items())]


def room_request(host, port, key, action, name="", answered=0, correct=0, timeout=2):
    with socket.create_connection((host,int(port)),timeout=timeout) as sock:
        sock.sendall((json.dumps({"key":key,"action":action,"name":name,"answered":answered,"correct":correct})+"\n").encode())
        f=sock.makefile("rb"); result=json.loads(f.readline(65536))
    if "error" in result: raise ValueError(result["error"])
    return result


class Trainer(NavigatorMixin):
    def __init__(self, root):
        self.session_live=False; self.nav_bookmarked_only=False; self._nav_return=None
        self.root=root; self.bank=load_questions(); self.data=read_store(); self.room=None; self.room_thread=None; self.room_info=None; self.client=None; self.client_name=""; self.relay_polling=False; self.relay_busy=False; self.relay_url=self.load_relay_url()
        self.root.title(APP_TITLE); self.root.geometry("1120x830"); self.root.minsize(850,700); self.root.configure(bg=BG)
        self.style(); self.build_shell(); self.show_home()
        self.root.protocol("WM_DELETE_WINDOW",self.close)

    def style(self):
        st=ttk.Style(); st.theme_use("clam")
        st.configure("TFrame",background=BG); st.configure("Panel.TFrame",background=PANEL)
        st.configure("TLabel",background=BG,foreground=FG,font=("Segoe UI",10)); st.configure("Muted.TLabel",background=BG,foreground=MUTED)
        st.configure("Panel.TLabel",background=PANEL,foreground=FG); st.configure("Title.TLabel",background=BG,foreground=FG,font=("Segoe UI",23,"bold"))
        st.configure("CardTitle.TLabel",background=PANEL,foreground=FG,font=("Segoe UI",17,"bold")); st.configure("Eyebrow.TLabel",background=PANEL,foreground=BLUE,font=("Segoe UI",9,"bold"))
        st.configure("TButton",font=("Segoe UI",10,"bold"),padding=(12,9),background=PANEL2,foreground=FG)
        st.map("TButton",background=[("active",BLUE)],foreground=[("active","white")])
        st.configure("Primary.TButton",background=BLUE,foreground="white"); st.map("Primary.TButton",background=[("active","#528cff")])
        st.configure("TCombobox",fieldbackground=PANEL2,background=PANEL2,foreground=FG,arrowcolor=FG); st.map("TCombobox",fieldbackground=[("readonly",PANEL2)],foreground=[("readonly",FG)])
        st.configure("TEntry",fieldbackground=PANEL2,foreground=FG,insertcolor=FG)
        st.configure("TCheckbutton",background=PANEL,foreground=FG); st.map("TCheckbutton",background=[("active",PANEL)],foreground=[("active",FG)])
        st.configure("TRadiobutton",background=PANEL,foreground=FG); st.map("TRadiobutton",background=[("active",PANEL)],foreground=[("active",FG)])
        st.configure("Horizontal.TProgressbar",background=BLUE,troughcolor=PANEL2,bordercolor=LINE,lightcolor=BLUE,darkcolor=BLUE)
        st.configure("Treeview",background=PANEL,fieldbackground=PANEL,foreground=FG,rowheight=27); st.configure("Treeview.Heading",background=PANEL2,foreground=FG)

    def build_shell(self):
        head=tk.Frame(self.root,bg=BG,height=60); head.pack(fill="x"); head.pack_propagate(False)
        tk.Label(head,text="IPMA  /  LEVEL D",bg=BG,fg=BLUE,font=("Segoe UI",10,"bold")).pack(side="left",padx=24)
        tk.Label(head,text="Lern- & Prüfungsumgebung",bg=BG,fg=FG,font=("Segoe UI",15,"bold")).pack(side="left")
        nav=tk.Frame(head,bg=BG); nav.pack(side="right",padx=22)
        tk.Button(nav,text="Start",command=self.show_home,bg=PANEL2,fg=FG,activebackground=LINE,activeforeground=FG,relief="flat",padx=14,pady=7).pack(side="left",padx=4)
        tk.Button(nav,text="Fortschritt",command=self.show_progress,bg=PANEL2,fg=FG,activebackground=LINE,activeforeground=FG,relief="flat",padx=14,pady=7).pack(side="left",padx=4)
        self.body=tk.Frame(self.root,bg=BG); self.body.pack(fill="both",expand=True,padx=25,pady=(10,4))
        self.footer=tk.Label(self.root,text="Copyright © KasselCreative",bg=BG,fg=MUTED,cursor="hand2",font=("Segoe UI",9,"underline")); self.footer.pack(pady=(0,7)); self.footer.bind("<Button-1>",lambda e:webbrowser.open("https://kasselcreative.myshopify.com/"))
        self.topline=tk.Label(self.body,text="",bg=BG,fg=GREEN,font=("Segoe UI",10,"bold")); self.topline.pack(fill="x")
        self.relay_url_var=tk.StringVar(value=self.relay_url)
        self.content=tk.Frame(self.body,bg=BG); self.content.pack(fill="both",expand=True)

    def clear(self):
        for w in self.content.winfo_children(): w.destroy()

    def show_home(self):
        self.clear(); n=len(self.bank); topics=len({q['topic'] for q in self.bank}); weak=weak_ids(self.data["weak"], {q["id"] for q in self.bank})
        self.content.columnconfigure(0,weight=1); self.content.rowconfigure(2,weight=1); self.content.rowconfigure(3,weight=0)
        ttk.Label(self.content,text="Dein Lernbereich",style="Title.TLabel").grid(row=0,column=0,sticky="w",pady=(4,0))
        ttk.Label(self.content,text=f"Offline-Lerntrainer  ·  Fragenbank {n} Fragen  ·  {topics} Themen  ·  pro Durchlauf bis zu 60 Fragen",style="Muted.TLabel").grid(row=1,column=0,sticky="w",pady=(0,8))
        grid=tk.Frame(self.content,bg=BG); grid.grid(row=2,column=0,sticky="nsew")
        grid.columnconfigure((0,1),weight=1,uniform="cards"); grid.rowconfigure((0,1,2),weight=1,uniform="rows")
        self.card(grid,0,0,"📖","IN DEINEM TEMPO","Lernen","Ohne Zeitlimit – jede Frage direkt prüfen und die Lösung sehen. Schwache Fragen kommen häufiger dran.","Lernmodus starten",self.start_learn)
        self.card(grid,0,1,"⏱","ZEITGESTEUERT","Prüfung simulieren","60 Fragen in 90 Min wie in der echten Prüfung, bestanden ab 55 %.","Prüfung starten",self.start_exam)
        self.card(grid,1,0,"◎","GEZIELT WIEDERHOLEN","Schwachstellen", "Fragen, die du bei den letzten Versuchen oft falsch hattest – gezielt wiederholen.","Ansehen",self.weak_menu,badge=len(weak),secondary=("Üben",self.start_weak))
        self.group_card(grid,1,1)
        self.card(grid,2,0,"✎","SEPARATER FRAGENKATALOG","PM-Prüfungsfragen (81)","Offene Fragen mit Musterlösungen · Prüfung mit allen 81 oder 60 zufälligen Fragen · Üben nach Kategorie.","Katalog öffnen",self.start_pm_catalog,colspan=2)
        filt=tk.Frame(self.content,bg=BG); filt.grid(row=3,column=0,sticky="ew",pady=(7,0))
        tk.Label(filt,text="Thema",bg=BG,fg=MUTED).pack(side="left")
        self.topic=tk.StringVar(value=ALL_TOPICS); self.topic_btn=tk.Button(filt,text=topic_button_text(ALL_TOPICS),command=self.topic_picker,bg=PANEL2,fg=FG,activebackground=LINE,activeforeground=FG,relief="flat",font=("Segoe UI",10,"bold"),padx=12,pady=5); self.topic_btn.pack(side="left",padx=7)
        tk.Label(filt,text="Fragetyp",bg=BG,fg=MUTED).pack(side="left",padx=(8,0)); self.qtype=tk.StringVar(value="Alle Fragetypen")
        ttk.Combobox(filt,textvariable=self.qtype,state="readonly",values=["Alle Fragetypen","Multiple Choice","Offene Fragen"],width=18).pack(side="left",padx=7)
        ttk.Button(filt,text="Fragen-Navigator",command=lambda:self.open_navigator(False)).pack(side="left",padx=(14,4))
        ttk.Button(filt,text="Gemerkte Fragen",command=lambda:self.open_navigator(True)).pack(side="left",padx=4)

    def topic_picker(self):
        """Themenauswahl mit farbigen IPMA-Gruppen (4.3 blau, 4.4 lila, 4.5 grün); scrollbar."""
        top=tk.Toplevel(self.root); top.title("Thema wählen"); top.configure(bg=BG); top.transient(self.root); top.geometry("600x660")
        def choose(value):
            self.topic.set(value); self.topic_btn.config(text=topic_button_text(value)); top.destroy()
        tk.Label(top,text="Thema wählen",bg=BG,fg=FG,font=("Segoe UI",15,"bold")).pack(anchor="w",padx=18,pady=(14,2))
        tk.Label(top,text="Gruppenbuttons wählen alle Kompetenzelemente einer IPMA-Gruppe. Zahlen = Fragen in der Fragenbank.",bg=BG,fg=MUTED,font=("Segoe UI",9),wraplength=540,justify="left").pack(anchor="w",padx=18,pady=(0,8))
        wrap=tk.Frame(top,bg=BG); wrap.pack(fill="both",expand=True,padx=18,pady=(0,14))
        canvas=tk.Canvas(wrap,bg=BG,highlightthickness=0); bar=ttk.Scrollbar(wrap,orient="vertical",command=canvas.yview)
        inner=tk.Frame(canvas,bg=BG)
        inner.bind("<Configure>",lambda e:canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0,0),window=inner,anchor="nw",width=540); canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left",fill="both",expand=True); bar.pack(side="right",fill="y")
        top.bind("<MouseWheel>",lambda e:canvas.yview_scroll(int(-e.delta/120),"units"))
        top.bind("<Button-4>",lambda e:canvas.yview_scroll(-1,"units")); top.bind("<Button-5>",lambda e:canvas.yview_scroll(1,"units"))
        counts={}
        for q in self.bank: counts[q["topic"]]=counts.get(q["topic"],0)+1
        def option(text,value,color,bold=False):
            row=tk.Frame(inner,bg=BG); row.pack(fill="x",pady=2)
            tk.Frame(row,bg=color,width=6).pack(side="left",fill="y")
            tk.Button(row,text=text,command=lambda:choose(value),bg=PANEL2,fg=FG,activebackground=LINE,activeforeground=FG,relief="flat",anchor="w",font=("Segoe UI",10,"bold" if bold else "normal"),padx=10,pady=5).pack(side="left",fill="x",expand=True,padx=(6,0))
        option("Alle Themen (14 Kompetenzelemente)",ALL_TOPICS,BLUE,bold=True)
        for code,gname,gdesc,color,items in TOPIC_GROUPS:
            n=sum(counts.get(key,0) for _,_,key in items)
            head=tk.Frame(inner,bg=BG); head.pack(fill="x",pady=(12,2))
            tk.Label(head,text=f"{code} {gname} · {gdesc}",bg=BG,fg=color,font=("Segoe UI",11,"bold")).pack(side="left")
            tk.Button(head,text=f"Gruppe {code} wählen ({n})",command=lambda c=code:choose(topic_group_key(c)),bg=color,fg="#111213",relief="flat",font=("Segoe UI",9,"bold"),padx=8,pady=3).pack(side="right")
            for num,title,key in items: option(f"{code} {num}. {title}   ·   {counts.get(key,0)} Fragen",key,color)

    def card(self,parent,row,col,icon,eyebrow,title,desc,button,command,badge=None,secondary=None,colspan=1):
        f=tk.Frame(parent,bg=PANEL,highlightbackground=LINE,highlightthickness=1,padx=17,pady=10); f.grid(row=row,column=col,columnspan=colspan,sticky="nsew",padx=6,pady=5)
        tk.Label(f,text=icon,bg=PANEL,fg=BLUE,font=("Segoe UI Emoji",20)).pack(anchor="w")
        tk.Label(f,text=eyebrow,bg=PANEL,fg=BLUE,font=("Segoe UI",8,"bold")).pack(anchor="w",pady=(2,0))
        title_row=tk.Frame(f,bg=PANEL); title_row.pack(anchor="w",fill="x")
        tk.Label(title_row,text=title,bg=PANEL,fg=FG,font=("Segoe UI",15,"bold")).pack(side="left")
        if badge is not None:
            tk.Label(title_row,text=str(badge),bg="#343a40",fg=FG,font=("Segoe UI",9,"bold"),padx=7,pady=1).pack(side="left",padx=8)
        tk.Label(f,text=desc,bg=PANEL,fg=MUTED,font=("Segoe UI",9),wraplength=455,justify="left").pack(anchor="w",fill="x",pady=(3,7))
        actions=tk.Frame(f,bg=PANEL); actions.pack(anchor="w",fill="x")
        tk.Button(actions,text=button,command=command,bg="#1f1f3d",fg="white",activebackground="#34345e",activeforeground="white",relief="flat",font=("Segoe UI",9,"bold"),padx=11,pady=6).pack(side="left")
        if secondary: tk.Button(actions,text=secondary[0],command=secondary[1],bg=PANEL,fg=FG,activebackground=PANEL2,activeforeground=FG,relief="solid",bd=1,font=("Segoe UI",9,"bold"),padx=10,pady=5).pack(side="left",padx=6)

    def group_card(self,parent,row,col):
        f=tk.Frame(parent,bg=PANEL,highlightbackground=LINE,highlightthickness=1,padx=17,pady=10); f.grid(row=row,column=col,sticky="nsew",padx=6,pady=5)
        tk.Label(f,text="♙",bg=PANEL,fg=BLUE,font=("Segoe UI Emoji",20)).pack(anchor="w")
        tk.Label(f,text="LERNGRUPPE",bg=PANEL,fg=BLUE,font=("Segoe UI",8,"bold")).pack(anchor="w",pady=(2,0))
        tk.Label(f,text="Gemeinsam lernen",bg=PANEL,fg=FG,font=("Segoe UI",15,"bold")).pack(anchor="w")
        tk.Label(f,text="Im gemeinsamen Lernmodus sehen alle denselben Code und erhalten dieselben Fragen in derselben Reihenfolge. Schwachstellen-Übungen beruhen auf deinem persönlichen Lernverlauf.",bg=PANEL,fg=MUTED,font=("Segoe UI",9),wraplength=455,justify="left").pack(anchor="w",fill="x",pady=(3,7))
        rowbox=tk.Frame(f,bg=PANEL); rowbox.pack(anchor="w",fill="x")
        self.home_joinvar=tk.StringVar(value="")
        entry=tk.Entry(rowbox,textvariable=self.home_joinvar,bg=PANEL2,fg=FG,insertbackground=FG,relief="flat",font=("Segoe UI",10),width=19)
        entry.insert(0,"Code eingeben"); entry.config(fg=MUTED)
        def focus_in(_):
            if entry.get()=="Code eingeben": entry.delete(0,"end"); entry.config(fg=FG)
        def focus_out(_):
            if not entry.get(): entry.insert(0,"Code eingeben"); entry.config(fg=MUTED)
        entry.bind("<FocusIn>",focus_in); entry.bind("<FocusOut>",focus_out); entry.pack(side="left",ipady=7,padx=(0,7))
        tk.Button(rowbox,text="Beitreten",command=self.join_code,bg="#1f1f3d",fg="white",activebackground="#34345e",activeforeground="white",relief="flat",font=("Segoe UI",9,"bold"),padx=10,pady=6).pack(side="left")
        tk.Button(f,text="Server-Einstellungen · LAN / Online",command=self.group_menu,bg=PANEL,fg=BLUE,activebackground=PANEL2,activeforeground=BLUE,relief="flat",font=("Segoe UI",8,"underline")).pack(anchor="w",pady=(4,0))

    def filtered(self):
        topics=topics_for_selection(self.topic.get())
        return [i for i,q in enumerate(self.bank) if (topics is None or q["topic"] in topics) and (self.qtype.get()=="Alle Fragetypen" or (self.qtype.get()=="Multiple Choice" and q["type"]=="multiple_choice") or (self.qtype.get()=="Offene Fragen" and q["type"]=="open"))]

    def start_exam(self):
        """Startet eine zufällige, zeitbegrenzte Prüfung vollständig offline."""
        ids=seeded_questions(self.bank,generate_code(),min(EXAM_COUNT,len(self.bank)))
        self.client=None
        self.launch(ids,"exam")

    def start_weak(self, ids=None):
        """Startet eine Übungsrunde mit den aktuell ermittelten Schwachstellen."""
        if ids is None: ids=weak_ids(self.data["weak"], {q["id"] for q in self.bank})
        weak=set(ids or [])
        indices=[i for i,q in enumerate(self.bank) if q["id"] in weak]
        if not indices:
            messagebox.showinfo("Schwachstellen","Noch keine Schwachstellen zum Üben vorhanden.")
            return
        self.client=None
        code=generate_code(); order=seeded_questions([self.bank[i] for i in indices],code,60)
        # Weakness lists are user-local, so their session code cannot safely synchronize across participants.
        self.launch([indices[j] for j in order],"weak")

    def weak_menu(self):
        ids=weak_ids(self.data["weak"], {q["id"] for q in self.bank}); self.clear(); ttk.Label(self.content,text=f"Schwachstellen · {len(ids)} Fragen",style="Title.TLabel").pack(anchor="w",pady=8)
        if not ids: ttk.Label(self.content,text="Noch keine Schwachstellen – beantworte Fragen im Lern- oder Prüfungsmodus.",style="Muted.TLabel").pack(anchor="w",pady=12)
        else:
            box=tk.Listbox(self.content,bg=PANEL,fg=FG,selectbackground=BLUE,height=16,relief="flat",font=("Segoe UI",10)); box.pack(fill="both",expand=True,pady=10)
            for i in ids: box.insert("end",f"{display_topic(self.bank[next((j for j,q in enumerate(self.bank) if q['id']==i),0)]['topic'])}  ·  {next((q['question'] for q in self.bank if q['id']==i),'')}")
        bar=ttk.Frame(self.content); bar.pack(fill="x",pady=8); ttk.Button(bar,text="Üben",style="Primary.TButton",command=lambda:self.start_weak(ids)).pack(side="left"); ttk.Button(bar,text="Zurück",command=self.show_home).pack(side="left",padx=8)

    def start_pm_catalog(self):
        """Auswahlseite für den separaten, offenen PM-Fragenkatalog."""
        self.clear()
        ttk.Label(self.content,text="PM-Prüfungsfragen · 81 offene Fragen",style="Title.TLabel").pack(anchor="w",pady=(8,4))
        ttk.Label(self.content,text="Dieser Katalog ist von der Hauptfragenbank getrennt. Musterlösungen ergänzen deine Selbsteinschätzung und Notiz.",style="Muted.TLabel",wraplength=900).pack(anchor="w",pady=(0,14))
        box=ttk.Frame(self.content); box.pack(anchor="w",fill="x",pady=5)
        ttk.Label(box,text="Prüfungsmodus:").pack(side="left",padx=(0,8))
        ttk.Button(box,text="Alle 81 Fragen",style="Primary.TButton",command=lambda:self.start_pm_run("exam",81)).pack(side="left",padx=4)
        ttk.Button(box,text="60 zufällige Fragen",command=lambda:self.start_pm_run("exam",60)).pack(side="left",padx=4)
        category= tk.StringVar(value=next(iter(pm_katalog.CATEGORIES)))
        ttk.Label(self.content,text="Üben nach Kategorie:").pack(anchor="w",pady=(18,4))
        ttk.Combobox(self.content,textvariable=category,state="readonly",values=list(pm_katalog.CATEGORIES),width=48).pack(anchor="w",pady=4)
        ttk.Button(self.content,text="Kategorie üben",style="Primary.TButton",command=lambda:self.start_pm_run("practice",category.get())).pack(anchor="w",pady=6)
        ttk.Button(self.content,text="Zur Startseite",command=self.show_home).pack(anchor="w",pady=(16,4))

    def start_pm_run(self, mode, selection):
        """Startet ausschließlich Fragen aus pm_katalog und niemals aus der Hauptbank."""
        questions=pm_katalog.QUESTIONS
        if mode=="exam":
            ids=list(range(len(questions)))
            random.shuffle(ids)
            ids=ids[:int(selection)]
        else:
            ids=[i for i,q in enumerate(questions) if q["category"]==selection]
            if not ids:
                messagebox.showinfo("PM-Katalog","Diese Kategorie enthält keine Fragen.")
                return
        self.pm_ids=ids; self.pm_pos=0; self.pm_mode=mode
        saved=load_pm_progress(); self.pm_responses=saved.get("responses",{}); self.pm_sessions=saved.get("sessions",[])
        self.pm_run_screen()

    def pm_run_screen(self):
        self.clear(); q=pm_katalog.QUESTIONS[self.pm_ids[self.pm_pos]]
        ttk.Label(self.content,text="PM-Prüfung" if self.pm_mode=="exam" else "PM-Kategorie üben",style="Title.TLabel").pack(anchor="w",pady=(6,4))
        ttk.Label(self.content,text=f"Frage {self.pm_pos+1} von {len(self.pm_ids)}  ·  {q['category']}",style="Muted.TLabel").pack(anchor="w",pady=4)
        panel=tk.Frame(self.content,bg=PANEL,padx=20,pady=18); panel.pack(fill="both",expand=True,pady=8)
        tk.Label(panel,text=q["question"],bg=PANEL,fg=FG,font=("Segoe UI",16,"bold"),wraplength=950,justify="left").pack(anchor="w",pady=(0,14))
        self.pm_solution_button=ttk.Button(panel,text="Musterlösung anzeigen",command=lambda:self.pm_show_solution(q))
        self.pm_solution_button.pack(anchor="w",pady=(0,8))
        self.pm_solution_panel=tk.Frame(panel,bg=PANEL2,padx=8,pady=6)
        tk.Label(self.pm_solution_panel,text="Lösung und Erklärung",bg=PANEL2,fg=BLUE,font=("Segoe UI",10,"bold")).pack(anchor="w",pady=(0,4))
        solution_body=tk.Frame(self.pm_solution_panel,bg=PANEL2)
        solution_body.pack(fill="x")
        self.pm_solution_text=tk.Text(solution_body,height=5,wrap="word",bg=PANEL2,fg=FG,relief="flat",font=("Segoe UI",10),padx=4,pady=3,state="disabled")
        solution_scroll=ttk.Scrollbar(solution_body,orient="vertical",command=self.pm_solution_text.yview)
        self.pm_solution_text.configure(yscrollcommand=solution_scroll.set)
        self.pm_solution_text.pack(side="left",fill="x",expand=True)
        solution_scroll.pack(side="right",fill="y")
        ttk.Label(panel,text="Deine Notiz / Antwort:").pack(anchor="w")
        self.pm_note=tk.Text(panel,height=5,wrap="word",bg=PANEL2,fg=FG,insertbackground=FG,relief="flat",font=("Segoe UI",11),padx=10,pady=8)
        self.pm_note.pack(fill="x",pady=6)
        old=self.pm_responses.get(q["id"],{})
        self.pm_note.insert("1.0",old.get("note",""))
        ttk.Label(panel,text="Selbsteinschätzung:").pack(anchor="w",pady=(6,2))
        self.pm_assessment=tk.StringVar(value=old.get("assessment",""))
        row=ttk.Frame(panel); row.pack(anchor="w")
        for value,label in (("knew","Wusste ich"),("partial","Teilweise"),("unknown","Nicht gewusst")):
            ttk.Radiobutton(row,text=label,value=value,variable=self.pm_assessment).pack(side="left",padx=(0,12))
        nav=ttk.Frame(self.content); nav.pack(fill="x",pady=8)
        ttk.Button(nav,text="Zurück",command=self.pm_previous).pack(side="left")
        ttk.Button(nav,text="Zur Startseite",command=self.pm_return_home).pack(side="left",padx=8)
        ttk.Button(nav,text="Weiter →",style="Primary.TButton",command=self.pm_next).pack(side="right")

    def pm_show_solution(self, question):
        """Blendet JSON-Lösung und Erklärung inline ein/aus, ohne Eingaben zu ändern."""
        if self.pm_solution_panel.winfo_manager():
            self.pm_solution_panel.pack_forget()
            self.pm_solution_button.configure(text="Musterlösung anzeigen")
            return
        text=f"Lösung:\n{question['loesung']}\n\nErklärung:\n{question['erklaerung']}"
        self.pm_solution_text.configure(state="normal")
        self.pm_solution_text.delete("1.0","end")
        self.pm_solution_text.insert("1.0",text)
        self.pm_solution_text.configure(state="disabled")
        self.pm_solution_panel.pack(fill="x",pady=(0,8))
        self.pm_solution_button.configure(text="Musterlösung verbergen")

    def pm_save_current(self):
        q=pm_katalog.QUESTIONS[self.pm_ids[self.pm_pos]]
        self.pm_responses[q["id"]]={"assessment":self.pm_assessment.get(),"note":self.pm_note.get("1.0","end-1c")}
        save_pm_progress(self.pm_responses,self.pm_sessions)

    def pm_previous(self):
        self.pm_save_current()
        if self.pm_pos>0: self.pm_pos-=1; self.pm_run_screen()

    def pm_next(self):
        self.pm_save_current()
        if self.pm_pos<len(self.pm_ids)-1:
            self.pm_pos+=1; self.pm_run_screen()
        else:
            self.pm_sessions.append({"date":datetime.now().isoformat(timespec="minutes"),"mode":self.pm_mode,"total":len(self.pm_ids),"question_ids":[pm_katalog.QUESTIONS[i]["id"] for i in self.pm_ids]})
            self.pm_sessions=self.pm_sessions[-500:]; save_pm_progress(self.pm_responses,self.pm_sessions)
            self.clear()
            ttk.Label(self.content,text="PM-Runde abgeschlossen",style="Title.TLabel").pack(anchor="w",pady=12)
            ttk.Label(self.content,text=f"Bearbeitet: {len(self.pm_ids)} Fragen · Notizen, Selbsteinschätzungen und Rundenverlauf separat gespeichert.",style="Muted.TLabel").pack(anchor="w",pady=6)
            ttk.Button(self.content,text="Zur PM-Auswahl",style="Primary.TButton",command=self.start_pm_catalog).pack(anchor="w",pady=6)
            ttk.Button(self.content,text="Zur Startseite",command=self.pm_return_home).pack(anchor="w",pady=4)

    def pm_return_home(self):
        if hasattr(self,"pm_note") and self.pm_note.winfo_exists(): self.pm_save_current()
        self.show_home()

    # --- Fragen-Navigator / Lesezeichen (siehe navigator.py) ---
    def _nav_groups(self): return TOPIC_GROUPS
    def persist_data(self): write_store(self.data)
    def reload_data(self): self.data=read_store()
    def nav_blocked_reason(self):
        if self.session_live and self.mode=="exam" and (getattr(self,"deadline",None) is None or time.time()<self.deadline): return "Während einer Prüfungssimulation ist der Navigator gesperrt. Bitte zuerst die Prüfung beenden."
        if self.session_live and self.client: return "Während einer Gruppen-Lernrunde ist der Navigator gesperrt. Bitte zuerst die Runde beenden."
        return None
    def session_active(self):
        return self.session_live and bool(getattr(self,"ids",None))
    def resume_session(self):
        self.quiz_screen(); self.render_question()
    def open_navigator(self, bookmarked_only=False):
        if self.nav_blocked_reason():
            messagebox.showinfo("Navigator gesperrt", self.nav_blocked_reason()); return
        self.nav_set_return(self.resume_session if self.session_active() else self.show_home)
        self.show_navigator(bookmarked_only)
    def toggle_current_bookmark(self):
        q=self.bank[self.ids[self.pos]]
        self.reload_data(); toggle_bookmark(self.data,q["id"]); self.persist_data()
        self.mark_btn.config(text="Merken entfernen" if q["id"] in self.data["bookmarks"] else "Merken")

    def load_relay_url(self):
        try: return (_writable_data_dir() / "relay_url.txt").read_text(encoding="utf-8").strip() or DEFAULT_RELAY_URL
        except OSError: return DEFAULT_RELAY_URL

    def save_relay_url(self):
        url=self.relay_url_var.get().strip().rstrip("/")
        try:
            if not url:
                raise ValueError("Für einen Online-Raum muss zuerst die URL eines erreichbaren Relay-Servers eingetragen werden. Ohne Server funktionieren Lernen, Prüfung, Schwachstellen und der LAN-Modus weiterhin offline.")
            try:
                from urllib.parse import urlparse
                parsed=urlparse(url)
                if not parsed.hostname or parsed.hostname.endswith((".invalid",".example",".test")):
                    raise ValueError("Die Relay-URL sieht nach einem Platzhalter aus. Bitte eine echte, erreichbare Serveradresse eintragen.")
                RelayClient(url)
            except ValueError as exc:
                raise ValueError(f"Die Relay-URL ist ungültig: {exc} Trage die Basis-URL deines eigenen, erreichbaren Servers ein.") from exc
            _writable_data_dir(); (DATA_DIR / "relay_url.txt").write_text(url,encoding="utf-8")
            self.relay_url=url; return True
        except Exception as e: messagebox.showerror("Server-URL",str(e)); return False

    def group_menu(self):
        self.clear(); ttk.Label(self.content,text="Gemeinsam lernen",style="Title.TLabel").pack(anchor="w",pady=8)
        ttk.Label(self.content,text="Wichtig: Online-Räume brauchen einen eigenen, erreichbaren Relay-Server (z. B. selbst gehostet). GitHub und Render sind nicht erforderlich. Ohne Online-Server kannst du den LAN-Modus im selben lokalen Netzwerk nutzen; Lernen, Prüfung und Fortschritt funktionieren vollständig offline.",style="Muted.TLabel",wraplength=900).pack(anchor="w",pady=6)
        ttk.Label(self.content,text="Online-Räume nutzen einen HTTP-Relay. Code und Beitritt starten dieselbe ungefilterte Standardkonfiguration mit 60 Fragen. Namen und beantwortet/richtig werden live synchronisiert; Filter und Schwachstellen bleiben lokal.",style="Muted.TLabel",wraplength=900).pack(anchor="w",pady=6)
        row=ttk.Frame(self.content); row.pack(fill="x",pady=8); ttk.Label(row,text="Relay-Server-URL").pack(side="left"); ttk.Entry(row,textvariable=self.relay_url_var,width=55).pack(side="left",padx=8,ipady=5); ttk.Button(row,text="Speichern",command=self.save_relay_url).pack(side="left")
        row=ttk.Frame(self.content); row.pack(fill="x",pady=12); self.joinvar=getattr(self,"home_joinvar",tk.StringVar()); ttk.Entry(row,textvariable=self.joinvar,width=18).pack(side="left",ipady=7); ttk.Button(row,text="Beitreten",style="Primary.TButton",command=self.join_code).pack(side="left",padx=8); ttk.Button(row,text="Online-Raum erstellen",command=self.host_room).pack(side="left",padx=8)
        if self.room_info:
            if self.room_info.get("lan"):
                room_status=f"LAN-Raum aktiv · Lerncode: {self.room_info['code']} · Port: {self.room_info['port']}"
            else:
                room_status=f"Online-Raum aktiv · Lerncode: {self.room_info['code']} · URL: {self.relay_url}"
            ttk.Label(self.content,text=room_status,style="Muted.TLabel",wraplength=900).pack(anchor="w",pady=8)
        ttk.Button(self.content,text="LAN-Raum starten (ohne Online-Server)",command=self.host_lan_room).pack(anchor="w",pady=6)
        lan=ttk.Frame(self.content); lan.pack(fill="x",pady=5)
        ttk.Label(lan,text="LAN-Host:Port").pack(side="left")
        self.lan_address_var=tk.StringVar(); ttk.Entry(lan,textvariable=self.lan_address_var,width=28).pack(side="left",padx=8,ipady=5)
        ttk.Button(lan,text="LAN beitreten (Code oben)",command=self.join_lan_room).pack(side="left")
        ttk.Button(self.content,text="Zurück",command=self.show_home).pack(anchor="w",pady=10)

    def _background(self, fn, on_success, on_error=None):
        def run():
            try:
                result=fn(); self.root.after(0,lambda:on_success(result))
            except Exception as exc:
                text=str(exc); self.root.after(0,lambda:(on_error(text) if on_error else messagebox.showerror("Online-Raum",text)))
        threading.Thread(target=run,daemon=True).start()

    def host_room(self):
        if not self.save_relay_url(): return
        name=simpledialog.askstring("Name","Dein Name für die Lernrunde:",parent=self.root) or "Host"
        if not name.strip(): name="Host"
        def create():
            api=RelayClient(self.relay_url); room=api.create_room(); code=normalize_code(room["code"]); joined=api.join_room(code,name.strip()[:32]); return (api,code,joined["token"])
        def done(result):
            api,code,token=result; self.client={"api":api,"code":code,"token":token}; self.client_name=name.strip()[:32]; self.room_info={"code":code,"api":api,"token":token}; self.group_menu()
            messagebox.showinfo("Online-Raum",f"Raum erstellt. Teile Lerncode {code}. Alle Teilnehmenden nutzen dieselbe Server-URL.")
        self._background(create,done)

    def host_lan_room(self):
        if self.room: messagebox.showinfo("LAN-Raum","LAN-Raum läuft bereits."); return
        try:
            code=generate_code(); self.room=RoomServer(("0.0.0.0",0),code); self.room_thread=threading.Thread(target=self.room.serve_forever,daemon=True); self.room_thread.start()
            port=self.room.server_address[1]
            try:
                probe=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); probe.connect(("192.0.2.1",9)); host_ip=probe.getsockname()[0]; probe.close()
            except OSError: host_ip="<LAN-IP dieses Computers>"
            self.room_info={"host":"127.0.0.1","port":port,"key":code,"code":code,"lan":True}
            self.client={"host":"127.0.0.1","port":port,"key":code}; self.client_name="Host"
            room_request("127.0.0.1",port,code,"join",self.client_name)
            messagebox.showinfo("LAN-Raum",f"LAN-Raum gestartet. Andere Geräte im selben Netzwerk tragen Host {host_ip}:{port} und Code {code} ein. Die Firewall muss eingehende Verbindungen auf diesem Port erlauben.")
        except (OSError, ValueError) as e: messagebox.showerror("LAN-Raum nicht verfügbar",str(e))

    def join_lan_room(self):
        try:
            code=normalize_code(self.joinvar.get())
            address=self.lan_address_var.get().strip()
            host,port_text=address.rsplit(":",1)
            port=int(port_text)
            if not host or not 1 <= port <= 65535: raise ValueError()
        except (ValueError, AttributeError):
            messagebox.showerror("LAN-Beitritt","Bitte einen gültigen 5-stelligen Lerncode und eine LAN-Adresse im Format 192.168.1.10:12345 eintragen.")
            return
        name=simpledialog.askstring("Name","Dein Name für die Lernrunde:",parent=self.root) or "Teilnehmer"
        if not name.strip(): name="Teilnehmer"
        try:
            result=room_request(host,port,code,"join",name.strip()[:32],timeout=3)
            self.client={"host":host,"port":port,"key":code}; self.client_name=name.strip()[:32]
            self.launch(seeded_questions(self.bank,code,60),"learn",code)
            self.display_members(result.get("members",[]))
        except (OSError, ValueError, json.JSONDecodeError) as e:
            messagebox.showerror("LAN-Beitritt fehlgeschlagen",f"Der LAN-Raum ist nicht erreichbar oder der Code stimmt nicht. Prüfe Host, Port, Firewall und Netzwerk. Details: {e}")

    def join_code(self):
        try:
            entered=getattr(self,"home_joinvar",None)
            raw=entered.get() if entered is not None else self.joinvar.get()
            if raw.strip()=="Code eingeben": raw=""
            p=decode_code(raw); ids=seeded_questions(self.bank,p["seed"],60)
        except Exception as e: messagebox.showerror("Code ungültig",str(e)); return
        if not self.relay_url_var.get().strip():
            self.group_menu()
            messagebox.showinfo("Server-Einstellungen","Für den Beitritt über den fünfstelligen Code wird ein Relay-Server benötigt. Trage die Server-URL ein oder nutze im Gruppenmenü den LAN-Beitritt mit Host und Port.")
            return
        name=simpledialog.askstring("Name","Dein Name für die Lernrunde:",parent=self.root) or "Teilnehmer"
        if not name.strip(): name="Teilnehmer"
        if not self.save_relay_url(): return
        def join():
            api=RelayClient(self.relay_url); result=api.join_room(p["seed"],name.strip()[:32]); return api,result["token"]
        def done(result):
            api,token=result; self.client={"api":api,"code":p["seed"],"token":token}; self.client_name=name.strip()[:32]; self.launch(ids,"learn",p["seed"])
        self._background(join,done)

    def start_learn(self):
        if self.room_info and not self.room_info.get("lan"):
            ids=seeded_questions(self.bank,self.room_info["code"],60); self.client={"api":self.room_info["api"],"code":self.room_info["code"],"token":self.room_info["token"]}; self.launch(ids,"learn",self.room_info["code"]); return
        if self.room_info and self.room_info.get("lan"):
            ids=seeded_questions(self.bank,self.room_info["code"],60)
            self.client={"host":"127.0.0.1","port":self.room_info["port"],"key":self.room_info["key"]}
            self.launch(ids,"learn",self.room_info["code"]); return
        candidates=self.filtered()
        if not candidates: messagebox.showinfo("Auswahl","Keine Fragen für diese Filter."); return
        self.client=None
        code=generate_code()
        if len(candidates)==len(self.bank):
            # A shared five-character code must reproduce precisely the same sequence on every client.
            ids=seeded_questions(self.bank,code,60)
            self.launch(ids,"learn",code)
        else:
            # Filtered local rounds retain weak-question weighting and do not advertise a misleading group code.
            weak=set(weak_ids(self.data["weak"], {q["id"] for q in self.bank}))
            ids=weighted_learning_questions(self.bank,code,weak,candidates,60)
            self.launch(ids,"learn")

    def launch(self,ids,mode,code=None,seed=None):
        self.ids=list(ids); self.mode=mode; self.code=code; self.seed=seed; self.answers={}; self.correct=set(); self.answered=set(); self.pos=0; self.started=time.time(); self.deadline=self.started+EXAM_SECONDS if mode=="exam" else None
        self.session_live=True; self.quiz_screen(); self.render_question()

    def quiz_screen(self):
        self.clear(); header=ttk.Frame(self.content); header.pack(fill="x",pady=5)
        name={"learn":"Lernmodus","weak":"Schwachstellen üben","exam":"Prüfungssimulation"}[self.mode]
        ttk.Label(header,text=name,style="Title.TLabel").pack(side="left"); self.timer_label=ttk.Label(header,text="",style="Muted.TLabel"); self.timer_label.pack(side="right")
        if self.code:
            share=tk.Frame(self.content,bg=PANEL,padx=10,pady=8); share.pack(fill="x",pady=7)
            tk.Label(share,text="Lerncode:",bg=PANEL,fg=GREEN,font=("Segoe UI",10,"bold")).pack(side="left",padx=(0,8))
            self.code_entry=tk.Entry(share,readonlybackground=PANEL,bg=PANEL,fg=GREEN,font=("Consolas",13,"bold"),width=8,justify="center",relief="flat")
            self.code_entry.insert(0,self.code); self.code_entry.configure(state="readonly"); self.code_entry.pack(side="left")
            self.code_entry.bind("<Control-a>",lambda e:(self.code_entry.selection_range(0,"end"),"break"))
            tk.Button(share,text="Code kopieren",command=self.copy_code,bg=PANEL2,fg=FG,activebackground=LINE,activeforeground=FG,relief="flat",padx=10,pady=5).pack(side="left",padx=9)
        elif self.mode=="exam":
            ttk.Label(self.content,text="Prüfungssimulationen haben keinen Gruppen-Lerncode.",style="Muted.TLabel").pack(anchor="w",pady=7)
        self.progress_label=ttk.Label(self.content,text="",style="Muted.TLabel"); self.progress_label.pack(fill="x",pady=5)
        self.progressbar=ttk.Progressbar(self.content,maximum=100); self.progressbar.pack(fill="x",pady=(0,12))
        self.qpanel=tk.Frame(self.content,bg=PANEL,padx=22,pady=20); self.qpanel.pack(fill="both",expand=True)
        self.topic_label=tk.Label(self.qpanel,text="",bg=PANEL,fg=BLUE,font=("Segoe UI",10,"bold")); self.topic_label.pack(anchor="w")
        self.question_label=tk.Label(self.qpanel,text="",bg=PANEL,fg=FG,font=("Segoe UI",16,"bold"),wraplength=960,justify="left",anchor="w"); self.question_label.pack(fill="x",anchor="w",pady=12)
        self.answer_count_badge=make_answer_count_badge(self.qpanel)
        self.answer_count_badge.pack(anchor="w",pady=(0,12))
        self.opts=tk.Frame(self.qpanel,bg=PANEL); self.opts.pack(fill="both",expand=True,anchor="nw")
        self.feedback=tk.Label(self.qpanel,text="",bg=PANEL,fg=FG,font=("Segoe UI",10),wraplength=950,justify="left",anchor="w"); self.feedback.pack(fill="x",pady=7)
        bottom=ttk.Frame(self.content); bottom.pack(fill="x",pady=12)
        self.prev_btn=ttk.Button(bottom,text="← Zurück",command=self.previous); self.prev_btn.pack(side="left")
        self.next_btn=ttk.Button(bottom,text="Weiter →",style="Primary.TButton",command=self.next); self.next_btn.pack(side="right")
        self.mark_btn=None
        if self.mode in ("learn","weak"):
            self.mark_btn=ttk.Button(bottom,text="Merken",command=self.toggle_current_bookmark); self.mark_btn.pack(side="right",padx=6)
            ttk.Button(bottom,text="Gemerkte Fragen",command=lambda:self.open_navigator(True)).pack(side="right",padx=6)
            ttk.Button(bottom,text="Fragen-Navigator",command=lambda:self.open_navigator(False)).pack(side="right",padx=6)
        self.live_label=ttk.Label(self.content,text="",style="Muted.TLabel"); self.live_label.pack(anchor="w")
        if self.mode=="exam": self.root.after(1000,self.tick)
        if self.client: self.root.after(1500,self.sync_room)

    def copy_code(self):
        if self.code:
            self.root.clipboard_clear(); self.root.clipboard_append(self.code)

    def render_question(self):
        for w in self.opts.winfo_children(): w.destroy()
        q=self.bank[self.ids[self.pos]]; self.topic_label.config(text=f"{display_topic(q['topic'])}  ·  {'Multiple Choice' if q['type']=='multiple_choice' else 'Offene Frage'}")
        self.question_label.config(text=q["question"])
        badge_text=answer_count_label(q)
        if badge_text:
            self.answer_count_badge.config(text=badge_text)
            if not self.answer_count_badge.winfo_manager():
                self.answer_count_badge.pack(before=self.opts,anchor="w",pady=(0,12))
        else:
            self.answer_count_badge.pack_forget()
        self.progress_label.config(text=f"Frage {self.pos+1} von {len(self.ids)}   ·   Gewusst/richtig: {len(self.correct)}")
        if getattr(self,"mark_btn",None) is not None:
            self.mark_btn.config(text="Merken entfernen" if is_bookmarked(self.data,q["id"]) else "Merken")
        self.progressbar["value"]=(self.pos+1)/len(self.ids)*100; self.prev_btn.config(state="normal" if self.pos else "disabled")
        self.feedback.config(text=""); self.choice_vars={}; self.checked=False
        ans=self.answers.get(self.pos,{})
        if q["type"]=="multiple_choice":
            for choice in q.get("choices",[]):
                v=tk.BooleanVar(value=choice["key"] in ans.get("picked",[])); self.choice_vars[choice["key"]]=v
                tk.Checkbutton(self.opts,text=choice["key"]+".  "+choice["text"].strip(),variable=v,bg=PANEL,fg=FG,selectcolor=PANEL2,activebackground=PANEL,activeforeground=FG,wraplength=900,justify="left",anchor="w",font=("Segoe UI",11),command=self.save_choices).pack(fill="x",anchor="w",pady=4)
            if self.mode!="exam": ttk.Button(self.opts,text="Antwort prüfen",style="Primary.TButton",command=self.grade_mc).pack(anchor="w",pady=8)
        else:
            self.open_text=tk.Text(self.opts,height=6,wrap="word",bg=PANEL2,fg=FG,insertbackground=FG,relief="flat",font=("Segoe UI",11),padx=10,pady=8); self.open_text.pack(fill="x",pady=8); self.open_text.insert("1.0",ans.get("text",""))
            if self.mode!="exam": ttk.Button(self.opts,text="Lösung einblenden",command=self.show_solution).pack(anchor="w",pady=6)
            else: ttk.Button(self.opts,text="Musterlösung & Selbsteinschätzung",command=self.show_solution).pack(anchor="w",pady=6)
        if ans.get("graded") and self.mode!="exam": self.show_feedback(q,ans.get("correct",False))
        if self.mode=="exam": self.timer_label.config(text="Zeit: 90:00")
        self.update_sync()

    def save_choices(self): self.answers[self.pos]={**self.answers.get(self.pos,{}),"picked":[k for k,v in self.choice_vars.items() if v.get()]}
    def grade_mc(self):
        q=self.bank[self.ids[self.pos]]; chosen={k for k,v in self.choice_vars.items() if v.get()}; ok=chosen==set(q.get("correct_answers",[])); self.answers[self.pos]={"picked":sorted(chosen),"graded":True,"correct":ok}; self.mark(ok); self.show_feedback(q,ok)
    def show_feedback(self,q,ok):
        correct=", ".join(q.get("correct_answers",[])); solution=q.get("explanation") or q.get("answer") or "Keine Musterlösung hinterlegt."
        self.feedback.config(fg=GREEN if ok else RED,text=("✓ Richtig." if ok else f"✗ Nicht ganz. Richtige Auswahl: {correct}\n" if q["type"]=="multiple_choice" else "Musterlösung eingeblendet.\n")+"\nLösung / Erläuterung:\n"+solution)
    def show_solution(self):
        q=self.bank[self.ids[self.pos]]; text=self.open_text.get("1.0","end-1c"); self.answers[self.pos]={"text":text}; self.feedback.config(text="Musterlösung:\n"+(q.get("answer") or q.get("explanation") or "Keine Musterlösung hinterlegt."),fg=FG)
        for w in self.opts.winfo_children():
            if isinstance(w,ttk.Button): w.destroy()
        row=ttk.Frame(self.opts); row.pack(anchor="w",pady=5); ttk.Label(row,text="Hast du ausreichend geantwortet?").pack(side="left",padx=4)
        ttk.Button(row,text="Ja, gewusst",command=lambda:self.grade_open(True)).pack(side="left",padx=4); ttk.Button(row,text="Noch üben",command=lambda:self.grade_open(False)).pack(side="left",padx=4)
    def grade_open(self,ok):
        q=self.bank[self.ids[self.pos]]; self.answers[self.pos]={"text":self.open_text.get("1.0","end-1c"),"graded":True,"correct":ok}; self.mark(ok); self.feedback.config(text="Selbsteinschätzung gespeichert.\n\nMusterlösung:\n"+(q.get("answer") or q.get("explanation") or "Keine Musterlösung hinterlegt."),fg=GREEN if ok else RED)
    def mark(self,ok):
        i=self.pos; first=i not in self.answered; self.answered.add(i); self.correct.discard(i)
        if ok:self.correct.add(i)
        q=self.bank[self.ids[i]]
        if first: record_answer(q["id"],ok)
        self.data=read_store(); self.progress_label.config(text=f"Frage {self.pos+1} von {len(self.ids)}   ·   Gewusst/richtig: {len(self.correct)}"); self.update_sync()
    def previous(self):
        self.save_current(); self.pos=max(0,self.pos-1); self.render_question()
    def next(self):
        self.save_current()
        q=self.bank[self.ids[self.pos]]
        if self.mode=="exam" and self.pos not in self.answered:
            if q["type"]=="multiple_choice": ok={k for k,v in self.choice_vars.items() if v.get()}==set(q.get("correct_answers",[]))
            else: ok=bool(self.answers.get(self.pos,{}).get("correct",False))
            self.mark(ok)
        if self.pos<len(self.ids)-1:self.pos+=1; self.render_question()
        else:self.finish()
    def save_current(self):
        q=self.bank[self.ids[self.pos]]
        if q["type"]=="open" and hasattr(self,"open_text"):
            self.answers[self.pos]={**self.answers.get(self.pos,{}),"text":self.open_text.get("1.0","end-1c")}
        elif q["type"]=="multiple_choice" and hasattr(self,"choice_vars"): self.save_choices()
    def tick(self):
        if not self.winfo_exists():return
        left=max(0,int(self.deadline-time.time())); self.timer_label.config(text=f"Restzeit: {left//60:02d}:{left%60:02d}")
        if left==0:self.finish()
        else:self.root.after(1000,self.tick)
    def finish(self):
        self.session_live=False
        if self.mode=="exam":
            if self.pos not in self.answered:
                q=self.bank[self.ids[self.pos]]
                if q["type"]=="multiple_choice": ok={k for k,v in getattr(self,"choice_vars",{}).items() if v.get()}==set(q.get("correct_answers",[]))
                else: ok=bool(self.answers.get(self.pos,{}).get("correct",False))
                self.mark(ok)
            total=len(self.ids); right=len(self.correct); score=exam_score(right,total); record_session("Prüfung",total,right); self.data=read_store(); self.clear()
            ttk.Label(self.content,text="Prüfung abgeschlossen",style="Title.TLabel").pack(anchor="w",pady=12)
            ttk.Label(self.content,text=f"{right} von {total} richtig  ·  {score['percent']:.0f} %",font=("Segoe UI",18,"bold")).pack(anchor="w",pady=10)
            ttk.Label(self.content,text="BESTANDEN" if score["passed"] else "NICHT BESTANDEN",foreground=GREEN if score["passed"] else RED,font=("Segoe UI",16,"bold")).pack(anchor="w",pady=8)
            ttk.Button(self.content,text="Neue 60 Fragen",style="Primary.TButton",command=self.start_exam).pack(anchor="w",pady=8); ttk.Button(self.content,text="Zur Startseite",command=self.show_home).pack(anchor="w",pady=5)
        else:
            record_session("Schwachstellen" if self.mode=="weak" else "Lernen",len(self.ids),len(self.correct)); self.data=read_store(); self.clear()
            ttk.Label(self.content,text="Lernrunde abgeschlossen",style="Title.TLabel").pack(anchor="w",pady=12)
            ttk.Label(self.content,text=f"{len(self.correct)} von {len(self.ids)} richtig / gewusst",font=("Segoe UI",18,"bold")).pack(anchor="w",pady=10)
            ttk.Label(self.content,text="Dein Durchlauf umfasst bis zu 60 Fragen. Filter können die Anzahl reduzieren.",style="Muted.TLabel").pack(anchor="w",pady=4)
            ttk.Button(self.content,text="Neue 60 Fragen",style="Primary.TButton",command=self.start_learn).pack(anchor="w",pady=8)
            if self.mode=="weak": ttk.Button(self.content,text="Schwachstellen erneut üben",command=self.start_weak).pack(anchor="w",pady=5)
            ttk.Button(self.content,text="Zur Startseite",command=self.show_home).pack(anchor="w",pady=5)
    def update_sync(self):
        if not self.client:return
        if "api" in self.client:
            if self.relay_busy:return
            self.relay_busy=True; client=self.client
            def work(): return client["api"].progress(client["code"],client["token"],len(self.answered),len(self.correct))["participants"]
            def done(members):
                self.relay_busy=False
                if self.winfo_exists(): self.display_members(members)
            def failed(error):
                self.relay_busy=False
                if self.winfo_exists(): self.live_label.config(text="Online-Synchronisation unterbrochen: "+error)
            self._background(work,done,failed); return
        if "host" in self.client:
            try:
                res=room_request(self.client["host"],self.client["port"],self.client["key"],"progress",self.client_name,len(self.answered),len(self.correct),timeout=1)
                self.display_members(res.get("members",[]))
            except Exception as e: self.live_label.config(text="LAN-Synchronisation unterbrochen: "+str(e))
    def sync_room(self):
        if not self.client or not self.content.winfo_exists():return
        self.update_sync(); self.root.after(3000,self.sync_room)
    def display_members(self,members):
        lines=[]
        for m in members:
            joined=datetime.fromtimestamp(m.get("joined",m.get("updated",time.time()))).strftime("%H:%M:%S")
            pct=round(100*m["correct"]/m["answered"]) if m["answered"] else 0
            lines.append(f"{m['name']} (beitrat {joined}): {m['answered']} beantwortet, {m['correct']} richtig ({pct}%)")
        self.live_label.config(text="Live-Fortschritt:  "+"  ·  ".join(lines))
        history=[]
        for member in members:
            for point in member.get("history",[]):
                at=datetime.fromtimestamp(point.get("time",time.time())).strftime("%H:%M:%S")
                history.append(f"{at} {member['name']}: {point['answered']} beantwortet / {point['correct']} richtig")
        if history:
            self.live_label.config(text=self.live_label.cget("text")+"\nVerlauf: "+" · ".join(history[-8:]))
    def close(self):
        if self.room:
            try:self.room.shutdown(); self.room.server_close()
            except Exception:pass
        self.root.destroy()
    def show_progress(self):
        self.data=read_store(); self.clear(); ttk.Label(self.content,text="Fortschritt über die Zeit",style="Title.TLabel").pack(anchor="w",pady=(8,12))
        sessions=self.data["sessions"]
        canvas=tk.Canvas(self.content,height=230,bg=PANEL,highlightthickness=0); canvas.pack(fill="x",pady=6)
        self.draw_chart(canvas,sessions)
        table=ttk.Treeview(self.content,columns=("date","mode","total","correct","percent"),show="headings",height=11)
        for col,title,width in [("date","Datum","190"),("mode","Modus","160"),("total","Fragen","90"),("correct","Richtig","90"),("percent","Trefferquote","130")]: table.heading(col,text=title); table.column(col,width=int(width),anchor="center")
        for s in reversed(sessions[-100:]):table.insert("","end",values=(s.get("date",""),s.get("mode",""),s.get("total",0),s.get("correct",0),str(s.get("percent",0))+" %"))
        table.pack(fill="both",expand=True,pady=8); ttk.Button(self.content,text="Zur Startseite",command=self.show_home).pack(anchor="w")
    def draw_chart(self,canvas,sessions):
        w=max(canvas.winfo_width(),700); h=230; canvas.delete("all"); canvas.create_text(15,14,text="Trefferquote pro abgeschlossener Lernrunde / Prüfung",anchor="nw",fill=MUTED,font=("Segoe UI",10))
        for y,pct in [(45,100),(120,50),(195,0)]:
            canvas.create_line(55,y,w-20,y,fill=LINE);canvas.create_text(48,y,text=str(pct)+"%",anchor="e",fill=MUTED,font=("Segoe UI",8))
        data=sessions[-35:]
        if not data:canvas.create_text(w/2,h/2,text="Noch kein Sitzungsverlauf vorhanden",fill=MUTED);return
        pts=[]
        for i,s in enumerate(data):
            x=60+(w-90)*(i/max(len(data)-1,1)); y=195-(max(0,min(100,int(s.get("percent",0))))/100)*150;pts.extend([x,y])
        if len(pts)>=4:canvas.create_line(*pts,fill=BLUE,width=3,smooth=True)
        for i,s in enumerate(data):
            x=60+(w-90)*(i/max(len(data)-1,1)); y=195-(max(0,min(100,int(s.get("percent",0))))/100)*150;canvas.create_oval(x-4,y-4,x+4,y+4,fill=GREEN,outline="")
    def winfo_exists(self):
        try:return bool(self.root.winfo_exists())
        except tk.TclError:return False


def main():
    """Start the GUI; surface otherwise-silent windowed-build failures."""
    try:
        # Load bundled JSON inside guarded startup so missing/corrupt data is reported clearly.
        pm_katalog.load_catalog(resource_path=resource_path)
        if tk is None:
            raise RuntimeError("Tkinter ist nicht verfügbar. Bitte eine vollständige Python-Installation verwenden.")
        root = tk.Tk()
        try:
            Trainer(root)
            root.mainloop()
        except Exception:
            try:
                root.destroy()
            except Exception:
                pass
            raise
    except Exception as exc:
        report_startup_error(exc)


if __name__ == "__main__":
    main()
