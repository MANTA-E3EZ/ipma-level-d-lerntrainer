"""Fragen-Navigator: Kachelübersicht aller Fragen, Filter, Lesezeichen.

Reine Funktionen (ohne Tk) für Status, Nummerierung, Filter und Zähler.
NavigatorMixin liefert die Oberfläche; sie ändert niemals Statistiken
(Antwortverlauf in data["weak"]) – nur data["bookmarks"] wird geschrieben.
"""
try:
    import tkinter as tk
    from tkinter import ttk, messagebox
except ImportError:  # headless / ohne libtk: reine Funktionen bleiben nutzbar
    tk = ttk = messagebox = None

STATUS_GREEN, STATUS_YELLOW, STATUS_RED, STATUS_GREY = "green", "yellow", "red", "grey"
STATUS_LABELS = {
    STATUS_GREEN: "Grün (≥ 75 %)",
    STATUS_YELLOW: "Gelb (50–74,9 %)",
    STATUS_RED: "Rot (< 50 %)",
    STATUS_GREY: "Grau (noch nicht beantwortet)",
}
STATUS_COLORS = {STATUS_GREEN: "#2e7d32", STATUS_YELLOW: "#f9a825", STATUS_RED: "#c62828", STATUS_GREY: "#9e9e9e"}
UNSORTED_CODE = "SONST"


def nav_status(correct, attempts):
    """Ampelstatus aus richtigen/gesamten Antworten. Grenzen: 75 % grün, 50 % gelb."""
    if not attempts:
        return STATUS_GREY
    if correct * 100 >= 75 * attempts:
        return STATUS_GREEN
    if correct * 100 >= 50 * attempts:
        return STATUS_YELLOW
    return STATUS_RED


def question_history(data, question_id):
    return list((data or {}).get("weak", {}).get(question_id, []) or [])


def question_status(data, question_id):
    hist = question_history(data, question_id)
    return nav_status(sum(1 for x in hist if x), len(hist))


def nav_sections(bank, groups):
    """Abschnitte je IPMA-Gruppe, Themen je Kompetenzelement, Fragen mit stabiler Nummer.

    Nummer = "<Element-Nr>.<laufende Nr>", Laufnummer nach Fragen-ID sortiert,
    unabhängig von Reihenfolge der Bank. Fragen ohne Gruppe landen in "Sonstige".
    """
    key_to_item = {}
    sections = []
    for code, title, _desc, _color, items in groups:
        section = {"code": code, "title": title, "topics": []}
        for num, item_title, key in items:
            topic = {"key": key, "num": num, "title": item_title, "questions": []}
            section["topics"].append(topic)
            key_to_item[key] = (section, topic)
        sections.append(section)
    indexed = sorted(enumerate(bank), key=lambda p: (str(p[1].get("id")), p[0]))
    per_topic_counter = {}
    for index, q in indexed:
        target = key_to_item.get(q.get("topic"))
        if target is None:
            sec = next((s for s in sections if s["code"] == UNSORTED_CODE), None)
            if sec is None:
                sec = {"code": UNSORTED_CODE, "title": "Sonstige", "topics": []}
                sections.append(sec)
            topic = next((t for t in sec["topics"] if t["key"] == q.get("topic")), None)
            if topic is None:
                topic = {"key": q.get("topic"), "num": 0, "title": str(q.get("topic")), "questions": []}
                sec["topics"].append(topic)
            key_to_item[q.get("topic")] = (sec, topic)
            target = (sec, topic)
        topic = target[1]
        n = per_topic_counter.get(q.get("topic"), 0) + 1
        per_topic_counter[q.get("topic")] = n
        topic["questions"].append({"index": index, "id": q.get("id"), "number": f"{topic['num']}.{n}"})
    return sections


def nav_filter(bank, data, topic_key=None, bookmarked_only=False, status=None):
    """Liefert Fragenindizes (Bankreihenfolge) passend zu den Filtern."""
    bookmarks = set((data or {}).get("bookmarks", []) or [])
    out = []
    for index, q in enumerate(bank):
        if topic_key and q.get("topic") != topic_key:
            continue
        if bookmarked_only and q.get("id") not in bookmarks:
            continue
        if status and question_status(data, q.get("id")) != status:
            continue
        out.append(index)
    return out


def nav_counts(bank, data, topic_key=None):
    counts = {STATUS_GREEN: 0, STATUS_YELLOW: 0, STATUS_RED: 0, STATUS_GREY: 0, "bookmarked": 0, "total": 0}
    bookmarks = set((data or {}).get("bookmarks", []) or [])
    for q in bank:
        if topic_key and q.get("topic") != topic_key:
            continue
        counts["total"] += 1
        counts[question_status(data, q.get("id"))] += 1
        if q.get("id") in bookmarks:
            counts["bookmarked"] += 1
    return counts


def is_bookmarked(data, question_id):
    return question_id in ((data or {}).get("bookmarks", []) or [])


def toggle_bookmark(data, question_id):
    """Schaltet das Lesezeichen um; ändert nur data["bookmarks"]. Gibt neuen Zustand zurück."""
    marks = data.setdefault("bookmarks", [])
    if question_id in marks:
        marks.remove(question_id)
        return False
    marks.append(question_id)
    return True


class NavigatorMixin:
    """Oberfläche des Navigators. Erwartet self.root, self.content, self.bank, self.data,
    self.clear(), self.show_home(), self.persist_data() und optional self.nav_blocked_reason()."""

    NAV_TILE_W = 52
    NAV_TILE_H = 34

    def nav_blocked_reason(self):
        return None

    def nav_return_callback(self):
        return getattr(self, "_nav_return", None) or self.show_home

    def nav_set_return(self, callback):
        self._nav_return = callback

    def nav_persist(self):
        self.persist_data()

    def nav_reload(self):
        reload = getattr(self, "reload_data", None)
        if callable(reload):
            reload()

    def show_navigator(self, bookmarked_only=False):
        reason = self.nav_blocked_reason()
        if reason:
            messagebox.showinfo("Navigator gesperrt", reason)
            return
        self.clear()
        self.nav_bookmarked_only = bool(bookmarked_only)
        if not hasattr(self, "nav_topic"):
            self.nav_topic = None
        if not hasattr(self, "nav_status_filter"):
            self.nav_status_filter = None
        sections = nav_sections(self.bank, self._nav_groups())
        title = "Gemerkte Fragen" if bookmarked_only else "Fragen-Navigator"
        ttk.Label(self.content, text=title, style="Title.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 6))
        bar = ttk.Frame(self.content)
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        labels = ["Alle Themen"]
        values = [None]
        for sec in sections:
            for t in sec["topics"]:
                labels.append(f"{t['num']} {t['title']}")
                values.append(t["key"])
        self._nav_topic_values = values
        combo = ttk.Combobox(bar, values=labels, state="readonly", width=50)
        combo.current(values.index(self.nav_topic) if self.nav_topic in values else 0)
        combo.pack(side="left", padx=(0, 8))
        combo.bind("<<ComboboxSelected>>", lambda _e: self._nav_set_topic(values[combo.current()]))
        for text, status in [("Alle", None), ("Grün", STATUS_GREEN), ("Gelb", STATUS_YELLOW), ("Rot", STATUS_RED), ("Grau", STATUS_GREY)]:
            ttk.Button(bar, text=text, command=lambda s=status: self._nav_set_status(s)).pack(side="left", padx=2)
        ttk.Button(bar, text="Zurück", command=lambda: self.nav_return_callback()()).pack(side="right")
        counts = nav_counts(self.bank, self.data, self.nav_topic)
        legend = ttk.Label(self.content, text=(
            f"Legende: Grün ≥75 %: {counts[STATUS_GREEN]}   Gelb 50–74,9 %: {counts[STATUS_YELLOW]}   "
            f"Rot <50 %: {counts[STATUS_RED]}   Grau offen: {counts[STATUS_GREY]}   "
            f"Gemerkt (rote Ecke): {counts['bookmarked']}   Gesamt: {counts['total']}"), style="Muted.TLabel")
        legend.grid(row=2, column=0, sticky="w", pady=(0, 6))
        wrap = ttk.Frame(self.content)
        wrap.grid(row=3, column=0, sticky="nsew")
        self.content.rowconfigure(3, weight=1)
        self.content.columnconfigure(0, weight=1)
        canvas = tk.Canvas(wrap, highlightthickness=0, height=420)
        scroll = ttk.Scrollbar(wrap, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.nav_canvas = canvas
        indices = nav_filter(self.bank, self.data, self.nav_topic, self.nav_bookmarked_only, self.nav_status_filter)
        visible = set(indices)
        x = y = 6
        maxw = 900
        for sec in sections:
            for t in sec["topics"]:
                for item in t["questions"]:
                    if item["index"] not in visible:
                        continue
                    q = self.bank[item["index"]]
                    status = question_status(self.data, q.get("id"))
                    if x + self.NAV_TILE_W > maxw:
                        x = 6
                        y += self.NAV_TILE_H + 6
                    canvas.create_rectangle(x, y, x + self.NAV_TILE_W, y + self.NAV_TILE_H, fill=STATUS_COLORS[status], outline="")
                    canvas.create_text(x + self.NAV_TILE_W / 2, y + self.NAV_TILE_H / 2, text=item["number"], fill="white", font=("Segoe UI", 9, "bold"))
                    if is_bookmarked(self.data, q.get("id")):
                        canvas.create_polygon(x + self.NAV_TILE_W - 12, y, x + self.NAV_TILE_W, y, x + self.NAV_TILE_W, y + 12, fill="#d32f2f", outline="")
                    tag = f"q{item['index']}"
                    canvas.create_rectangle(x, y, x + self.NAV_TILE_W, y + self.NAV_TILE_H, fill="", outline="", tags=(tag,))
                    canvas.tag_bind(tag, "<Button-1>", lambda _e, i=item["index"]: self.show_nav_detail(i))
                    x += self.NAV_TILE_W + 6
        if not indices:
            canvas.create_text(10, 10, anchor="nw", text="Keine Fragen für diese Filter.", font=("Segoe UI", 10))
            y = 30
        canvas.configure(scrollregion=(0, 0, maxw, y + self.NAV_TILE_H + 12))

    def _nav_groups(self):
        return []

    def _nav_set_topic(self, key):
        self.nav_topic = key
        self.show_navigator(self.nav_bookmarked_only)

    def _nav_set_status(self, status):
        self.nav_status_filter = status
        self.show_navigator(self.nav_bookmarked_only)

    def nav_option_pairs(self, q):
        """(Schlüssel, Text)-Paare für MC-Choices (dict mit key/text) oder einfache Listen."""
        pairs = []
        for i, c in enumerate(q.get("choices") or q.get("options") or []):
            if isinstance(c, dict):
                pairs.append((str(c.get("key", i)), str(c.get("text", "")).strip()))
            elif isinstance(c, (list, tuple)) and len(c) == 2:
                pairs.append((str(c[0]), str(c[1]).strip()))
            else:
                pairs.append((str(i), str(c)))
        return pairs

    def nav_neighbours(self, index):
        ids = nav_filter(self.bank, self.data, getattr(self, "nav_topic", None), getattr(self, "nav_bookmarked_only", False), getattr(self, "nav_status_filter", None))
        if index not in ids:
            return None, None
        pos = ids.index(index)
        return (ids[pos - 1] if pos > 0 else None), (ids[pos + 1] if pos + 1 < len(ids) else None)

    def show_nav_detail(self, index):
        self.clear()
        q = self.bank[index]
        qid = q.get("id")
        status = question_status(self.data, qid)
        self._nav_detail_index = index
        ttk.Label(self.content, text=f"{q.get('topic', '')}  ·  Status: {STATUS_LABELS[status]}", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(self.content, text=str(q.get("question", "")), wraplength=820, justify="left").grid(row=1, column=0, sticky="w", pady=8)
        correct = set(q.get("correct_answers", []) or [])
        opt_text = "\n".join(f"{'✔ ' if k in correct else ''}{k}) {v}" for k, v in self.nav_option_pairs(q))
        if opt_text:
            ttk.Label(self.content, text=opt_text, wraplength=820, justify="left").grid(row=2, column=0, sticky="w")
        solution = q.get("answer") or q.get("explanation") or "Keine Musterlösung hinterlegt."
        ttk.Label(self.content, text="Lösung:\n" + str(solution), wraplength=820, justify="left").grid(row=3, column=0, sticky="w", pady=6)
        if q.get("explanation") and q.get("explanation") != q.get("answer"):
            ttk.Label(self.content, text="Erklärung:\n" + str(q.get("explanation")), wraplength=820, justify="left").grid(row=4, column=0, sticky="w")
        btns = ttk.Frame(self.content)
        btns.grid(row=5, column=0, sticky="w", pady=10)
        prev_i, next_i = self.nav_neighbours(index)
        ttk.Button(btns, text="← Vorherige", state=("normal" if prev_i is not None else "disabled"), command=lambda: self.show_nav_detail(prev_i)).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Nächste →", state=("normal" if next_i is not None else "disabled"), command=lambda: self.show_nav_detail(next_i)).pack(side="left", padx=(0, 12))
        self.nav_mark_button = ttk.Button(btns, text=self._nav_mark_text(qid), command=lambda: self.nav_toggle_current())
        self.nav_mark_button.pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="Zurück zur Übersicht", command=lambda: self.show_navigator(self.nav_bookmarked_only)).pack(side="left")

    def _nav_mark_text(self, qid):
        return "Merken entfernen" if is_bookmarked(self.data, qid) else "Merken"

    def nav_toggle_current(self):
        q = self.bank[self._nav_detail_index]
        self.nav_reload()
        toggle_bookmark(self.data, q.get("id"))
        self.nav_persist()
        self.nav_mark_button.config(text=self._nav_mark_text(q.get("id")))
