"""IPMA Level D Lerntrainer – offline desktop app with optional LAN progress room."""
import hashlib, json, random, re, secrets, socket, socketserver, sys, threading, time, webbrowser, urllib.request, urllib.error
from datetime import datetime
from pathlib import Path
try:
    import tkinter as tk
    from tkinter import ttk, messagebox, simpledialog
except ImportError:
    tk = None
    ttk = messagebox = simpledialog = None

APP_TITLE = "IPMA Level D – Lerntrainer"
BG, PANEL, PANEL2, FG, MUTED, BLUE, GREEN, RED, LINE = "#f4f7fb", "#ffffff", "#e9efff", "#18243b", "#708096", "#3168e0", "#16805a", "#a33333", "#e5eaf1"
PASS_PERCENT, EXAM_COUNT, EXAM_SECONDS = 55, 60, 90 * 60
DATA_DIR = Path.home() / ".ipma_trainer"
DEFAULT_RELAY_URL = ""  # Online-Funktionen erst nach eigener Relay-URL-Konfiguration


def resource_path(name):
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / name


def load_questions(path=None):
    html = Path(path or resource_path("index.html")).read_text(encoding="utf-8")
    match = re.search(r'<script\s+id="question-bank"\s+type="application/json"[^>]*>(.*?)</script>', html, re.S | re.I)
    if not match: raise ValueError("In index.html wurde keine eingebettete Fragenbank gefunden.")
    bank = json.loads(match.group(1))
    if not isinstance(bank, list) or not bank: raise ValueError("Die Fragenbank ist leer oder ungültig.")
    for q in bank:
        if not all(k in q for k in ("id", "topic", "question", "type")): raise ValueError("Ungültiger Fragensatz")
    return bank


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


def weak_ids(history):
    """IDs falsch beantworteter Fragen, falls Fehler mindestens so häufig wie richtig in letzten 3."""
    result=[]
    for qid, attempts in history.items():
        recent=attempts[-3:]; wrong=sum(not bool(x) for x in recent); right=len(recent)-wrong
        if wrong >= 1 and wrong >= right: result.append(qid)
    return result


def user_store():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR / "progress.json"


def read_store(path=None):
    p=Path(path) if path else user_store()
    if not p.exists(): return {"weak": {}, "sessions": []}
    try:
        obj=json.loads(p.read_text(encoding="utf8"))
        if not isinstance(obj, dict): raise ValueError()
        obj.setdefault("weak", {}); obj.setdefault("sessions", [])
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


class Trainer:
    def __init__(self, root):
        self.root=root; self.bank=load_questions(); self.data=read_store(); self.room=None; self.room_thread=None; self.room_info=None; self.client=None; self.client_name=""; self.relay_polling=False; self.relay_busy=False; self.relay_url=self.load_relay_url()
        self.root.title(APP_TITLE); self.root.geometry("1120x820"); self.root.minsize(850,650); self.root.configure(bg=BG)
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
        st.configure("TCombobox",fieldbackground=PANEL2,background=PANEL2,foreground=FG); st.configure("Treeview",background=PANEL,fieldbackground=PANEL,foreground=FG,rowheight=27); st.configure("Treeview.Heading",background=PANEL2,foreground=FG)

    def build_shell(self):
        head=tk.Frame(self.root,bg="#ffffff",height=68); head.pack(fill="x"); head.pack_propagate(False)
        tk.Label(head,text="IPMA  /  LEVEL D",bg="#ffffff",fg=BLUE,font=("Segoe UI",10,"bold")).pack(side="left",padx=24)
        tk.Label(head,text="Lern- & Prüfungsumgebung",bg="#ffffff",fg=FG,font=("Segoe UI",15,"bold")).pack(side="left")
        nav=tk.Frame(head,bg="#ffffff"); nav.pack(side="right",padx=22)
        tk.Button(nav,text="Start",command=self.show_home,bg="#e9efff",fg=FG,relief="flat",padx=18,pady=9).pack(side="left",padx=4)
        tk.Button(nav,text="Fortschritt",command=self.show_progress,bg="#e9efff",fg=FG,relief="flat",padx=18,pady=9).pack(side="left",padx=4)
        self.body=ttk.Frame(self.root,padding=(26,20)); self.body.pack(fill="both",expand=True)
        self.footer=tk.Label(self.root,text="Copyright © KasselCreative",bg=BG,fg=MUTED,cursor="hand2",font=("Segoe UI",9,"underline")); self.footer.pack(pady=(0,10)); self.footer.bind("<Button-1>",lambda e:webbrowser.open("https://kasselcreative.myshopify.com/"))
        self.topline=tk.Label(self.body,text="",bg=BG,fg=GREEN,font=("Segoe UI",10,"bold")); self.topline.pack(fill="x")
        self.content=ttk.Frame(self.body); self.content.pack(fill="both",expand=True)

    def clear(self):
        for w in self.content.winfo_children(): w.destroy()

    def show_home(self):
        self.clear(); n=len(self.bank); topics=len({q['topic'] for q in self.bank}); weak=weak_ids(self.data["weak"])
        ttk.Label(self.content,text="Dein Lernbereich",style="Title.TLabel").pack(anchor="w",pady=(8,3))
        ttk.Label(self.content,text=f"Offline-Lerntrainer  ·  {n} Fragen  ·  {topics} Themen  ·  Fortschritt lokal gespeichert",style="Muted.TLabel").pack(anchor="w",pady=(0,18))
        grid=tk.Frame(self.content,bg=BG); grid.pack(fill="both",expand=True); grid.columnconfigure((0,1),weight=1,uniform="c"); grid.rowconfigure((0,1),weight=1,uniform="r")
        self.card(grid,0,0,"📖","IN DEINEM TEMPO","Lernen","Ohne Zeitlimit – jede Frage direkt prüfen. Schwache Fragen kommen häufiger dran.","Lernmodus starten",self.start_learn)
        self.card(grid,0,1,"⏱","ZEITGESTEUERT","Prüfung simulieren","60 Fragen in 90 Minuten. Bestanden ab 55 %.","Prüfung starten",self.start_exam)
        self.card(grid,1,0,"🎯","GEZIELT WIEDERHOLEN",f"Schwachstellen  ·  {len(weak)}","Deine wiederholt falsch beantworteten Fragen.","Ansehen   /   Üben",self.weak_menu)
        self.card(grid,1,1,"👥","LERNGRUPPE","Gemeinsam lernen","Seed-Code teilt die Reihenfolge offline. Optionaler Live-Raum zeigt Teilnehmer-Fortschritt über Netzwerk.","Code eingeben / Live-Raum",self.group_menu)
        filt=tk.Frame(self.content,bg=BG); filt.pack(fill="x",pady=(12,0))
        tk.Label(filt,text="Thema",bg=BG,fg=MUTED).pack(side="left")
        self.topic=tk.StringVar(value="Alle Themen"); ttk.Combobox(filt,textvariable=self.topic,state="readonly",values=["Alle Themen"]+sorted({q['topic'] for q in self.bank}),width=28).pack(side="left",padx=8)
        tk.Label(filt,text="Fragetyp",bg=BG,fg=MUTED).pack(side="left",padx=(12,0)); self.qtype=tk.StringVar(value="Alle Fragetypen")
        ttk.Combobox(filt,textvariable=self.qtype,state="readonly",values=["Alle Fragetypen","Multiple Choice","Offene Fragen"],width=20).pack(side="left",padx=8)

    def card(self,parent,row,col,icon,eyebrow,title,desc,button,command):
        f=tk.Frame(parent,bg=PANEL,highlightbackground=LINE,highlightthickness=1,padx=19,pady=15); f.grid(row=row,column=col,sticky="nsew",padx=7,pady=7)
        tk.Label(f,text=icon,bg=PANEL,fg=BLUE,font=("Segoe UI Emoji",22)).pack(anchor="w")
        tk.Label(f,text=eyebrow,bg=PANEL,fg=BLUE,font=("Segoe UI",9,"bold")).pack(anchor="w",pady=(7,1))
        tk.Label(f,text=title,bg=PANEL,fg=FG,font=("Segoe UI",17,"bold")).pack(anchor="w")
        tk.Label(f,text=desc,bg=PANEL,fg=MUTED,font=("Segoe UI",10),wraplength=440,justify="left").pack(anchor="w",fill="x",pady=(5,12))
        tk.Button(f,text=button,command=command,bg=BLUE,fg="white",activebackground="#2356c7",activeforeground="white",relief="flat",font=("Segoe UI",10,"bold"),padx=12,pady=8).pack(anchor="w")

    def filtered(self):
        return [i for i,q in enumerate(self.bank) if (self.topic.get()=="Alle Themen" or q["topic"]==self.topic.get()) and (self.qtype.get()=="Alle Fragetypen" or (self.qtype.get()=="Multiple Choice" and q["type"]=="multiple_choice") or (self.qtype.get()=="Offene Fragen" and q["type"]=="open"))]

    def start_exam(self):
        """Startet eine zufällige, zeitbegrenzte Prüfung vollständig offline."""
        ids=seeded_questions(self.bank,generate_code(),min(EXAM_COUNT,len(self.bank)))
        self.client=None
        self.launch(ids,"exam")

    def start_weak(self, ids=None):
        """Startet eine Übungsrunde mit den aktuell ermittelten Schwachstellen."""
        if ids is None: ids=weak_ids(self.data["weak"])
        weak=set(ids or [])
        indices=[i for i,q in enumerate(self.bank) if q["id"] in weak]
        if not indices:
            messagebox.showinfo("Schwachstellen","Noch keine Schwachstellen zum Üben vorhanden.")
            return
        self.client=None
        self.launch(indices,"weak")

    def weak_menu(self):
        ids=weak_ids(self.data["weak"]); self.clear(); ttk.Label(self.content,text=f"Schwachstellen · {len(ids)} Fragen",style="Title.TLabel").pack(anchor="w",pady=8)
        if not ids: ttk.Label(self.content,text="Noch keine Schwachstellen – beantworte Fragen im Lern- oder Prüfungsmodus.",style="Muted.TLabel").pack(anchor="w",pady=12)
        else:
            box=tk.Listbox(self.content,bg=PANEL,fg=FG,selectbackground=BLUE,height=16,relief="flat",font=("Segoe UI",10)); box.pack(fill="both",expand=True,pady=10)
            for i in ids: box.insert("end",f"{self.bank[next((j for j,q in enumerate(self.bank) if q['id']==i),0)]['topic']}  ·  {next((q['question'] for q in self.bank if q['id']==i),'')}")
        bar=ttk.Frame(self.content); bar.pack(fill="x",pady=8); ttk.Button(bar,text="Üben",style="Primary.TButton",command=lambda:self.start_weak(ids)).pack(side="left"); ttk.Button(bar,text="Zurück",command=self.show_home).pack(side="left",padx=8)

    def load_relay_url(self):
        try: return (DATA_DIR / "relay_url.txt").read_text(encoding="utf-8").strip() or DEFAULT_RELAY_URL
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
            DATA_DIR.mkdir(parents=True,exist_ok=True); (DATA_DIR / "relay_url.txt").write_text(url,encoding="utf-8")
            self.relay_url=url; return True
        except Exception as e: messagebox.showerror("Server-URL",str(e)); return False

    def group_menu(self):
        self.clear(); ttk.Label(self.content,text="Gemeinsam lernen",style="Title.TLabel").pack(anchor="w",pady=8)
        ttk.Label(self.content,text="Wichtig: Online-Räume brauchen einen eigenen, erreichbaren Relay-Server (z. B. selbst gehostet). GitHub und Render sind nicht erforderlich. Ohne Online-Server kannst du den LAN-Modus im selben lokalen Netzwerk nutzen; Lernen, Prüfung und Fortschritt funktionieren vollständig offline.",style="Muted.TLabel",wraplength=900).pack(anchor="w",pady=6)
        ttk.Label(self.content,text="Online-Räume nutzen einen HTTP-Relay. Code und Beitritt starten dieselbe ungefilterte Standardkonfiguration mit allen Fragen. Namen und beantwortet/richtig werden live synchronisiert; Filter und Schwachstellen bleiben lokal.",style="Muted.TLabel",wraplength=900).pack(anchor="w",pady=6)
        row=ttk.Frame(self.content); row.pack(fill="x",pady=8); ttk.Label(row,text="Relay-Server-URL").pack(side="left"); self.relay_url_var=tk.StringVar(value=self.relay_url); ttk.Entry(row,textvariable=self.relay_url_var,width=55).pack(side="left",padx=8,ipady=5); ttk.Button(row,text="Speichern",command=self.save_relay_url).pack(side="left")
        row=ttk.Frame(self.content); row.pack(fill="x",pady=12); self.joinvar=tk.StringVar(); ttk.Entry(row,textvariable=self.joinvar,width=18).pack(side="left",ipady=7); ttk.Button(row,text="Beitreten",style="Primary.TButton",command=self.join_code).pack(side="left",padx=8); ttk.Button(row,text="Online-Raum erstellen",command=self.host_room).pack(side="left",padx=8)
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
            self.launch(seeded_questions(self.bank,code,len(self.bank)),"learn",code)
            self.display_members(result.get("members",[]))
        except (OSError, ValueError, json.JSONDecodeError) as e:
            messagebox.showerror("LAN-Beitritt fehlgeschlagen",f"Der LAN-Raum ist nicht erreichbar oder der Code stimmt nicht. Prüfe Host, Port, Firewall und Netzwerk. Details: {e}")

    def join_code(self):
        try:
            p=decode_code(self.joinvar.get()); ids=seeded_questions(self.bank,p["seed"],len(self.bank))
        except Exception as e: messagebox.showerror("Code ungültig",str(e)); return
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
            ids=seeded_questions(self.bank,self.room_info["code"],len(self.bank)); self.client={"api":self.room_info["api"],"code":self.room_info["code"],"token":self.room_info["token"]}; self.launch(ids,"learn",self.room_info["code"]); return
        if self.room_info and self.room_info.get("lan"):
            ids=seeded_questions(self.bank,self.room_info["code"],len(self.bank))
            self.client={"host":"127.0.0.1","port":self.room_info["port"],"key":self.room_info["key"]}
            self.launch(ids,"learn",self.room_info["code"]); return
        candidates=self.filtered()
        if not candidates: messagebox.showinfo("Auswahl","Keine Fragen für diese Filter."); return
        self.client=None
        if len(candidates)==len(self.bank):
            code=generate_code(); ids=seeded_questions(self.bank,code,len(self.bank)); self.launch(ids,"learn",code)
        else:
            seed=random.SystemRandom().randrange(1,2**31); rng=random.Random(seed); pool=list(candidates); ids=[]; weak=set(weak_ids(self.data["weak"]))
            while pool and len(ids)<min(60,len(pool)):
                weights=[4 if self.bank[i]["id"] in weak else 1 for i in pool]; n=rng.choices(range(len(pool)),weights=weights,k=1)[0]; ids.append(pool.pop(n))
            self.launch(ids,"learn")

    def launch(self,ids,mode,code=None,seed=None):
        self.ids=list(ids); self.mode=mode; self.code=code; self.seed=seed; self.answers={}; self.correct=set(); self.answered=set(); self.pos=0; self.started=time.time(); self.deadline=self.started+EXAM_SECONDS if mode=="exam" else None
        self.quiz_screen(); self.render_question()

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
            tk.Button(share,text="Code kopieren",command=self.copy_code,bg="#e9efff",fg=FG,relief="flat",padx=10,pady=5).pack(side="left",padx=9)
        elif self.mode=="exam":
            ttk.Label(self.content,text="Prüfungssimulationen haben keinen Gruppen-Lerncode.",style="Muted.TLabel").pack(anchor="w",pady=7)
        self.progress_label=ttk.Label(self.content,text="",style="Muted.TLabel"); self.progress_label.pack(fill="x",pady=5)
        self.progressbar=ttk.Progressbar(self.content,maximum=100); self.progressbar.pack(fill="x",pady=(0,12))
        self.qpanel=tk.Frame(self.content,bg=PANEL,padx=22,pady=20); self.qpanel.pack(fill="both",expand=True)
        self.topic_label=tk.Label(self.qpanel,text="",bg=PANEL,fg=BLUE,font=("Segoe UI",10,"bold")); self.topic_label.pack(anchor="w")
        self.question_label=tk.Label(self.qpanel,text="",bg=PANEL,fg=FG,font=("Segoe UI",16,"bold"),wraplength=960,justify="left",anchor="w"); self.question_label.pack(fill="x",anchor="w",pady=12)
        self.opts=tk.Frame(self.qpanel,bg=PANEL); self.opts.pack(fill="both",expand=True,anchor="nw")
        self.feedback=tk.Label(self.qpanel,text="",bg=PANEL,fg=FG,font=("Segoe UI",10),wraplength=950,justify="left",anchor="w"); self.feedback.pack(fill="x",pady=7)
        bottom=ttk.Frame(self.content); bottom.pack(fill="x",pady=12)
        self.prev_btn=ttk.Button(bottom,text="← Zurück",command=self.previous); self.prev_btn.pack(side="left")
        self.next_btn=ttk.Button(bottom,text="Weiter →",style="Primary.TButton",command=self.next); self.next_btn.pack(side="right")
        self.live_label=ttk.Label(self.content,text="",style="Muted.TLabel"); self.live_label.pack(anchor="w")
        if self.mode=="exam": self.root.after(1000,self.tick)
        if self.client: self.root.after(1500,self.sync_room)

    def copy_code(self):
        if self.code:
            self.root.clipboard_clear(); self.root.clipboard_append(self.code)

    def render_question(self):
        for w in self.opts.winfo_children(): w.destroy()
        q=self.bank[self.ids[self.pos]]; self.topic_label.config(text=f"{q['topic']}  ·  {'Multiple Choice' if q['type']=='multiple_choice' else 'Offene Frage'}")
        self.question_label.config(text=q["question"]); self.progress_label.config(text=f"Frage {self.pos+1} von {len(self.ids)}   ·   Gewusst/richtig: {len(self.correct)}")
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
            ttk.Button(self.content,text="Zur Startseite",command=self.show_home).pack(anchor="w",pady=15)
        else:
            record_session("Schwachstellen" if self.mode=="weak" else "Lernen",len(self.ids),len(self.correct)); self.data=read_store()
            messagebox.showinfo("Lernrunde beendet",f"Als richtig/gewusst: {len(self.correct)} von {len(self.ids)}")
            self.show_home()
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
    root=tk.Tk()
    try:Trainer(root)
    except Exception as e:messagebox.showerror("Fehler beim Laden",str(e));root.destroy();return
    root.mainloop()
if __name__=="__main__":main()
