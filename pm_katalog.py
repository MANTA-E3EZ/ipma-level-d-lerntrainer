"""Separater PM-Prüfungsfragen-Katalog, vollständig aus pm_loesungen.json geladen."""
from collections import OrderedDict
import json
from pathlib import Path
import sys


class PMKatalogFehler(RuntimeError):
    """Verständlicher Fehler beim Lesen oder Validieren des PM-Katalogs."""


def _default_resource_path(name):
    """Fallback auch für PyInstaller-Modi."""
    base = getattr(sys, "_MEIPASS", None) if getattr(sys, "frozen", False) else None
    if not base:
        base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    return Path(base) / name


def load_catalog(path=None, resource_path=None):
    """Lädt JSON und erhält die öffentlichen CATEGORIES/QUESTIONS-Felder."""
    source = Path(path) if path is not None else Path((resource_path or _default_resource_path)("pm_loesungen.json"))
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
        rows = data["fragen"]
        if not isinstance(rows, list) or len(rows) != data.get("anzahl"):
            raise ValueError("ungültige Fragenliste oder abweichende Anzahl")
        questions, categories, ids = [], OrderedDict(), set()
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("Frage ist kein Objekt")
            qid, category = row["id"], row["kategorie"]
            question, solution, explanation = row["frage"], row["loesung"], row["erklaerung"]
            if not all(isinstance(x, str) and x.strip() for x in (qid, category, question, solution, explanation)):
                raise ValueError("id, kategorie, frage, loesung und erklaerung müssen nicht-leere Texte sein")
            if qid in ids:
                raise ValueError(f"doppelte Fragen-ID: {qid}")
            ids.add(qid)
            categories.setdefault(category, []).append(question)
            questions.append({"id": qid, "category": category, "question": question,
                              "loesung": solution, "erklaerung": explanation})
        if not questions or not categories:
            raise ValueError("Katalog enthält keine Fragen/Kategorien")
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise PMKatalogFehler(f"PM-Fragenkatalog konnte nicht geladen werden ({source}): {exc}") from exc
    global CATEGORIES, QUESTIONS, DATA_PATH
    CATEGORIES, QUESTIONS, DATA_PATH, LOAD_ERROR = dict(categories), questions, source, None
    return CATEGORIES, QUESTIONS


CATEGORIES, QUESTIONS, DATA_PATH = {}, [], None
LOAD_ERROR = None
try:
    load_catalog()
except PMKatalogFehler as exc:
    # Do not abort module import (especially in a windowed build); main() reports it.
    LOAD_ERROR = exc
