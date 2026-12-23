import ast, socket, tempfile, threading, unittest
from pathlib import Path
import main

class TrainerLogicTests(unittest.TestCase):
    def test_trainer_method_references_exist(self):
        """Regression: every called or UI-bound Trainer method must be defined."""
        source = Path(main.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        trainer = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "Trainer")
        methods = {node.name for node in trainer.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        nav_tree = ast.parse(Path(main.__file__).with_name("navigator.py").read_text(encoding="utf-8"))
        for cls in nav_tree.body:
            if isinstance(cls, ast.ClassDef) and cls.name == "NavigatorMixin":
                methods |= {node.name for node in cls.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        references = []
        for node in ast.walk(trainer):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "self":
                references.append((node.func.attr, node.lineno))
            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    value = keyword.value
                    if keyword.arg == "command" and isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name) and value.value.id == "self":
                        references.append((value.attr, node.lineno))
        missing = sorted({(name, line) for name, line in references if name not in methods})
        self.assertEqual(missing, [], f"Nicht definierte Trainer-Methodenreferenzen: {missing}")

    def test_offline_default_has_no_placeholder_relay(self):
        self.assertEqual(main.DEFAULT_RELAY_URL, "")
        with self.assertRaisesRegex(ValueError, "Server-URL"):
            main.RelayClient(main.DEFAULT_RELAY_URL)
        with tempfile.TemporaryDirectory() as d:
            main.DATA_DIR = Path(d)
            class Entry:
                def get(self): return "https://relay.invalid"
            class Messages:
                errors = []
                @classmethod
                def showerror(cls, title, text): cls.errors.append((title, text))
            previous = (getattr(main, "relay_url_var", None), main.messagebox)
            trainer = type("FakeTrainer", (), {"relay_url_var": Entry()})()
            trainer.save_relay_url = main.Trainer.save_relay_url.__get__(trainer, type(trainer))
            main.messagebox = Messages
            try:
                self.assertFalse(trainer.save_relay_url())
                self.assertTrue(Messages.errors)
                self.assertIn("Relay-URL", Messages.errors[0][1])
            finally:
                main.messagebox = previous[1]

    def test_question_load(self):
        bank=main.load_questions(); self.assertEqual(len(bank),506); self.assertEqual(len({q['topic'] for q in bank}),14)
        from collections import Counter
        expected={'Strategie':37,'Governance Strukturen Prozesse':39,'Macht Interessen':29,'Persönliche Kommunikation':34,
                  'Projektdesign':44,'Anforderungen Ziele':37,'Leistungsumfang Lieferobjekte':34,'Ablauf Termine':30,
                  'Organisation Information Dokumentation':36,'Kosten Finanzierung':37,'Ressourcen':36,'Planung Steuerung':44,
                  'Chancen Risiken':36,'Stakeholder':33}
        self.assertEqual(Counter(q['topic'] for q in bank),expected)
        self.assertEqual(len({q['id'] for q in bank}),506)
    def test_active_bank_topics_and_ids_are_stable(self):
        bank=main.load_questions()
        self.assertEqual({q['topic'] for q in bank},{'Strategie','Governance Strukturen Prozesse','Macht Interessen','Persönliche Kommunikation','Projektdesign','Anforderungen Ziele','Leistungsumfang Lieferobjekte','Ablauf Termine','Organisation Information Dokumentation','Kosten Finanzierung','Ressourcen','Planung Steuerung','Chancen Risiken','Stakeholder'})
        ids={q['id'] for q in bank}
        self.assertEqual(len(ids),506)
        self.assertTrue(all(q['id'].startswith(('T3-','T4-','T5-','T6-','T7-','T9-','T10-','T11-','T12-','T13-','T14-','T16-','T17-','T18-')) for q in bank))

    def test_answer_count_labels_and_mc_bank_integrity(self):
        self.assertEqual(main.answer_count_label({"type":"multiple_choice","correct_answers":["A"]}),"Wähle 1 Antwort")
        self.assertEqual(main.answer_count_label({"type":"multiple_choice","correct_answers":["A","B"]}),"Wähle 2 Antworten")
        self.assertEqual(main.answer_count_label({"type":"open","correct_answers":["A"]}),"")
        from collections import Counter
        mc=[q for q in main.load_questions() if q["type"]=="multiple_choice"]
        self.assertEqual(len(mc),262)
        counts=Counter(len(q.get("correct_answers",[])) for q in mc)
        self.assertTrue(all(n>=1 for n in counts),f"MC-Fragen ohne korrekte Antwort: {[q['id'] for q in mc if not q.get('correct_answers')]}")
        for q in mc:
            n=len(q["correct_answers"])
            self.assertEqual(main.answer_count_label(q),f"Wähle {n} {'Antwort' if n==1 else 'Antworten'}",q['id'])
        self.assertEqual(sum(counts.values()),262)
        self.mc_answer_distribution=dict(sorted(counts.items()))

    def test_badge_uses_red_background_and_white_bold_text(self):
        class FakeLabel:
            def __init__(self,parent,**kwargs): self.parent=parent; self.options=kwargs
        old_tk=main.tk
        try:
            main.tk=type("FakeTk",(),{"Label":FakeLabel})
            badge=main.make_answer_count_badge(object())
            self.assertEqual(badge.options["bg"],"#c62828")
            self.assertEqual(badge.options["fg"],"#ffffff")
            self.assertIn("bold",badge.options["font"])
        finally:
            main.tk=old_tk
    def test_seed_reproducible(self):
        bank=main.load_questions(); self.assertEqual(main.seeded_questions(bank,12345),main.seeded_questions(bank,12345)); self.assertNotEqual(main.seeded_questions(bank,12345),main.seeded_questions(bank,8))
    def test_code_length_and_alphabet(self):
        code=main.generate_code(); self.assertEqual(len(code),5); self.assertTrue(set(code)<=set(main.CODE_ALPHABET)); self.assertEqual(main.normalize_code(code),code)
    def test_same_code_same_deterministic_order(self):
        bank=main.load_questions(); code='A2B3C'
        self.assertEqual(main.seeded_questions(bank,code,len(bank)),main.seeded_questions(bank,code,len(bank)))
    def test_different_codes_different_order(self):
        bank=main.load_questions()
        self.assertNotEqual(main.seeded_questions(bank,'A2B3C',len(bank)),main.seeded_questions(bank,'D4E5F',len(bank)))
    def test_code_parse_case_spaces_and_hyphens(self):
        self.assertEqual(main.decode_code(' a2-b 3c '),{'v':2,'mode':'learn','seed':'A2B3C'})
    def test_invalid_codes_rejected(self):
        for code in ('ABCD','A2B3CD','A2B0C','A2BIC','A2B-C*'):
            with self.subTest(code=code), self.assertRaises(ValueError): main.decode_code(code)
    def test_code_has_no_legacy_prefix_or_payload(self):
        code=main.encode_code({'v':2,'mode':'learn','seed':'A2B3C','ids':list(range(506))})
        self.assertEqual(code,'A2B3C'); self.assertEqual(len(code),5); self.assertNotIn('IPMA',code)
    def test_weak_history_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'progress.json'; main.save_result('q1',False,'learn',1,0,p); main.save_result('q1',True,'learn',1,1,p); main.save_result('q2',False,'exam',1,0,p)
            data=main.read_store(p); self.assertEqual(set(main.weak_ids(data['weak'])),{'q1','q2'}); self.assertEqual(len(data['sessions']),3)
            self.assertEqual(main.weak_ids(data['weak'], {'q1'}), ['q1'])
    def test_exam_threshold(self):
        self.assertTrue(main.exam_score(33,60)['passed']); self.assertFalse(main.exam_score(32,60)['passed']); self.assertEqual(main.exam_score(33,60)['percent'],55.0)
    def test_socket_room_two_clients(self):
        srv=main.RoomServer(('127.0.0.1',0),'A2B3C'); thread=threading.Thread(target=srv.serve_forever,daemon=True); thread.start()
        try:
            host,port=srv.server_address
            a=main.room_request(host,port,'A2B3C','join','Alice'); self.assertEqual(a['members'][0]['name'],'Alice')
            b=main.room_request(host,port,'A2B3C','progress','Bob',5,3); self.assertEqual(len(b['members']),2)
            c=main.room_request(host,port,'A2B3C','get'); self.assertEqual({x['name'] for x in c['members']},{'Alice','Bob'})
        finally:srv.shutdown();srv.server_close()


    def test_learn_round_is_60_and_same_code_repeats_sequence(self):
        bank=main.load_questions()
        a=main.seeded_questions(bank,"A2B3C",60)
        b=main.seeded_questions(bank,"A2B3C",60)
        self.assertEqual(len(a),60); self.assertEqual(a,b)
        self.assertEqual(len(set(a)),60)

    def test_weighted_filtered_round_is_deterministic_and_capped(self):
        bank=main.load_questions(); candidates=list(range(12))
        first=main.weighted_learning_questions(bank,"A2B3C",(),candidates,60)
        self.assertEqual(len(first),12)
        self.assertEqual(first,main.weighted_learning_questions(bank,"A2B3C",(),candidates,60))

    def test_exam_round_is_60(self):
        self.assertEqual(len(main.seeded_questions(main.load_questions(),"D4E5F",main.EXAM_COUNT)),60)

    def test_home_constructs_four_cards_headless(self):
        # Exercise the real show_home/card/group_card methods without an X server.
        class Widget:
            instances=[]
            def __init__(self,parent=None,**kw):
                self.kw=kw; self.children=[]; self.text=kw.get("text",""); self.parent=parent; self.gridkw={}
                Widget.instances.append(self)
                if hasattr(parent,"children"): parent.children.append(self)
            def pack(self,*a,**k): return self
            def grid(self,*a,**k): self.gridkw=k; return self
            def pack_propagate(self,*a,**k): pass
            def columnconfigure(self,*a,**k): pass
            def rowconfigure(self,*a,**k): pass
            def bind(self,*a,**k): pass
            def insert(self,*a,**k): pass
            def config(self,*a,**k): pass
            def destroy(self): pass
            def winfo_children(self): return self.children
            def get(self): return self.text
        class Var:
            def __init__(self,value=""): self.value=value
            def get(self): return self.value
        class FakeTk:
            Frame=Label=Button=Entry=Widget
            StringVar=Var
        class FakeTtk:
            Frame=Label=Button=Widget
            class Combobox(Widget): pass
        oldtk,oldttk=main.tk,main.ttk
        try:
            Widget.instances=[]
            main.tk=FakeTk; main.ttk=FakeTtk
            trainer=main.Trainer.__new__(main.Trainer)
            trainer.content=Widget(); trainer.data={"weak":{}}; trainer.bank=main.load_questions()
            trainer.clear=main.Trainer.clear.__get__(trainer)
            trainer.card=main.Trainer.card.__get__(trainer); trainer.group_card=main.Trainer.group_card.__get__(trainer)
            trainer.start_learn=lambda:None; trainer.start_exam=lambda:None; trainer.weak_menu=lambda:None
            trainer.start_weak=lambda:None; trainer.group_menu=lambda:None; trainer.join_code=lambda:None
            main.Trainer.show_home(trainer)
            self.assertTrue(any("506 Fragen" in c.text and "14 Themen" in c.text for c in Widget.instances))
            # Four UI cards are installed by calls to card/group_card on a single 2x2 grid.
            grid=next(c for c in Widget.instances if c.gridkw.get("row")==2 and c.kw.get("bg")==main.BG)
            self.assertEqual(sum(1 for c in grid.children if c.gridkw.get("row") in (0,1)),4)
        finally:
            main.tk,main.ttk=oldtk,oldttk


class PMCatalogTests(unittest.TestCase):
    def test_pm_question_count_categories_and_duplicates(self):
        import pm_katalog
        self.assertEqual(len(pm_katalog.QUESTIONS),81)
        self.assertEqual(len(pm_katalog.CATEGORIES),12)
        self.assertEqual([len(v) for v in pm_katalog.CATEGORIES.values()],[7,9,5,12,12,8,8,4,6,4,5,1])
        texts=[q['question'] for q in pm_katalog.QUESTIONS]
        self.assertEqual(len(set(texts)),81)
        self.assertEqual(len({q['id'] for q in pm_katalog.QUESTIONS}),81)
        self.assertEqual({q['category'] for q in pm_katalog.QUESTIONS},set(pm_katalog.CATEGORIES))
        self.assertTrue(all(q.get('loesung') and q.get('erklaerung') for q in pm_katalog.QUESTIONS))


    def test_pm_json_is_single_source_and_matches_original(self):
        import json, pm_katalog
        from collections import Counter
        data=json.loads((Path(pm_katalog.__file__).parent/'pm_loesungen.json').read_text(encoding='utf-8'))
        self.assertEqual(data['anzahl'],81)
        self.assertEqual(len(pm_katalog.QUESTIONS),81)
        self.assertEqual(len(pm_katalog.CATEGORIES),12)
        self.assertEqual(len({q['id'] for q in pm_katalog.QUESTIONS}),81)
        self.assertEqual(Counter(q['category'] for q in pm_katalog.QUESTIONS),Counter({k:len(v) for k,v in pm_katalog.CATEGORIES.items()}))
        for actual, source in zip(pm_katalog.QUESTIONS,data['fragen']):
            self.assertEqual((actual['id'],actual['category'],actual['question'],actual['loesung'],actual['erklaerung']),
                             (source['id'],source['kategorie'],source['frage'],source['loesung'],source['erklaerung']))
            self.assertTrue(actual['loesung'].strip()); self.assertTrue(actual['erklaerung'].strip())
        source_lines=Path('/mnt/user-data/uploads/Prüfungsfragen.txt').read_text(encoding='utf-8').splitlines()[1:]
        categories=set(pm_katalog.CATEGORIES)
        original=[]; category=None
        for line in source_lines:
            if not line: continue
            if line in categories: category=line
            else: original.append((category,line))
        self.assertEqual([(q['category'],q['question']) for q in pm_katalog.QUESTIONS],original)

    def test_pm_json_load_errors_and_frozen_resource(self):
        import pm_katalog
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            missing=Path(tmp)/'missing.json'
            with self.assertRaisesRegex(pm_katalog.PMKatalogFehler,'konnte nicht geladen werden'):
                pm_katalog.load_catalog(path=missing)
            corrupt=Path(tmp)/'pm_loesungen.json'; corrupt.write_text('{ kaputt',encoding='utf-8')
            with self.assertRaisesRegex(pm_katalog.PMKatalogFehler,'konnte nicht geladen werden'):
                pm_katalog.load_catalog(path=corrupt)
            with patch.object(pm_katalog.sys,'_MEIPASS',tmp,create=True), patch.object(pm_katalog.sys,'frozen',True,create=True):
                # Copy only fixture data into the simulated PyInstaller resource directory.
                source=Path(pm_katalog.__file__).parent/'pm_loesungen.json'
                corrupt.write_bytes(source.read_bytes())
                cats, questions=pm_katalog.load_catalog(resource_path=main.resource_path)
                self.assertEqual((len(cats),len(questions)),(12,81))
                self.assertEqual(pm_katalog.DATA_PATH,Path(tmp)/'pm_loesungen.json')

    def test_pm_run_screen_builds_solution_button_headlessly(self):
        import pm_katalog
        class Widget:
            made=[]
            def __init__(self,parent=None,**kw):
                self.parent=parent; self.kw=kw; self.text=kw.get('text',''); self.children=[]
                Widget.made.append(self)
                if hasattr(parent,'children'): parent.children.append(self)
            def pack(self,*a,**k): self.managed=True; return self
            def pack_forget(self): self.managed=False
            def winfo_manager(self): return "pack" if getattr(self,"managed",False) else ""
            def configure(self,**kw): self.kw.update(kw)
            config=configure
            def insert(self,*a,**k): self.inserted=(a,k)
            def delete(self,*a,**k): self.deleted=(a,k)
            def yview(self,*a,**k): pass
            def set(self,*a,**k): pass
        class Var:
            def __init__(self,value=''): self.value=value
            def get(self): return self.value
        class FakeTk:
            Frame=Label=Text=Widget
            StringVar=Var
        class FakeTtk:
            Frame=Label=Button=Radiobutton=Widget
            class Scrollbar(Widget): pass
        oldtk,oldttk=main.tk,main.ttk
        try:
            Widget.made=[]; main.tk=FakeTk; main.ttk=FakeTtk
            h=main.Trainer.__new__(main.Trainer); h.content=Widget(); h.pm_ids=[0]; h.pm_pos=0; h.pm_mode='exam'
            h.pm_responses={pm_katalog.QUESTIONS[0]['id']:{'note':'gespeicherte Notiz','assessment':'partial'}}
            h.clear=lambda:None
            main.Trainer.pm_run_screen(h)
            btn=next(w for w in Widget.made if w.kw.get('text')=='Musterlösung anzeigen')
            self.assertTrue(callable(btn.kw['command']))
            self.assertTrue(any(w.kw.get('text')=='Deine Notiz / Antwort:' for w in Widget.made))
            self.assertTrue(any(w.kw.get('text')=='Wusste ich' for w in Widget.made))
            self.assertFalse(h.pm_solution_panel.winfo_manager())
            btn.kw['command']()
            self.assertEqual(btn.kw['text'],'Musterlösung verbergen')
            self.assertTrue(h.pm_solution_panel.winfo_manager())
            shown=h.pm_solution_text.inserted[0][1]
            self.assertIn(pm_katalog.QUESTIONS[0]['loesung'],shown)
            self.assertIn(pm_katalog.QUESTIONS[0]['erklaerung'],shown)
            btn.kw['command']()
            self.assertEqual(btn.kw['text'],'Musterlösung anzeigen')
            self.assertFalse(h.pm_solution_panel.winfo_manager())
            h.pm_ids=[0,1]; h.pm_pos=1
            main.Trainer.pm_run_screen(h)
            self.assertFalse(h.pm_solution_panel.winfo_manager())
            self.assertEqual(h.pm_solution_button.kw['text'],'Musterlösung anzeigen')
            h.pm_solution_button.kw['command']()
            self.assertIn(pm_katalog.QUESTIONS[1]['loesung'],h.pm_solution_text.inserted[0][1])
        finally: main.tk,main.ttk=oldtk,oldttk

    def test_pm_solution_handler_has_no_messagebox_call(self):
        tree=ast.parse(Path(main.__file__).read_text(encoding="utf-8"))
        trainer=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="Trainer")
        method=next(n for n in trainer.body if isinstance(n,ast.FunctionDef) and n.name=="pm_show_solution")
        calls=[n for n in ast.walk(method) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and isinstance(n.func.value,ast.Name) and n.func.value.id=="messagebox"]
        self.assertEqual(calls,[])

    def test_pm_solution_handler_toggles_inline_without_touching_progress(self):
        class Widget:
            def __init__(self): self.managed=False; self.options={}; self.content=""
            def winfo_manager(self): return "pack" if self.managed else ""
            def pack(self,**kwargs): self.managed=True
            def pack_forget(self): self.managed=False
            def configure(self,**kwargs): self.options.update(kwargs)
            def delete(self,*args): self.content=""
            def insert(self,*args): self.content=args[1]
        q=__import__('pm_katalog').QUESTIONS[0]
        h=main.Trainer.__new__(main.Trainer)
        h.pm_solution_panel=Widget(); h.pm_solution_button=Widget(); h.pm_solution_text=Widget()
        h.pm_responses={q['id']:{'note':'Meine Notiz','assessment':'partial'}}
        main.Trainer.pm_show_solution(h,q)
        self.assertTrue(h.pm_solution_panel.managed)
        self.assertEqual(h.pm_solution_button.options['text'],'Musterlösung verbergen')
        self.assertIn(q['loesung'],h.pm_solution_text.content)
        self.assertIn(q['erklaerung'],h.pm_solution_text.content)
        main.Trainer.pm_show_solution(h,q)
        self.assertFalse(h.pm_solution_panel.managed)
        self.assertEqual(h.pm_solution_button.options['text'],'Musterlösung anzeigen')
        self.assertEqual(h.pm_responses[q['id']],{'note':'Meine Notiz','assessment':'partial'})

    def test_pm_catalog_separate_and_progress_file(self):
        import pm_katalog
        self.assertEqual(len(main.load_questions()),506)
        self.assertTrue(set(q['question'] for q in pm_katalog.QUESTIONS).isdisjoint(q['question'] for q in main.load_questions()))
        with tempfile.TemporaryDirectory() as d:
            original=main.DATA_DIR; main.DATA_DIR=Path(d)
            try:
                responses={'pm-01-01':{'assessment':'partial','note':'Merke ich mir'}}
                main.save_pm_progress(responses)
                self.assertEqual(main.load_pm_progress(),{'responses':responses,'sessions':[]})
                self.assertTrue((Path(d)/'pm_progress.json').exists())
                self.assertFalse((Path(d)/'progress.json').exists())
            finally: main.DATA_DIR=original

    def test_pm_start_only_uses_pm_catalog(self):
        import pm_katalog
        class Harness:
            def clear(self): pass
            def pm_run_screen(self): pass
        h=main.Trainer.__new__(main.Trainer)
        h.clear=lambda:None; h.pm_run_screen=lambda:None
        main.Trainer.start_pm_run(h,'practice','Risikomanagement')
        self.assertEqual(len(h.pm_ids),12)
        self.assertTrue(all(pm_katalog.QUESTIONS[i]['category']=='Risikomanagement' for i in h.pm_ids))
        main.Trainer.start_pm_run(h,'exam',81)
        self.assertEqual(set(h.pm_ids),set(range(81)))
        main.Trainer.start_pm_run(h,'exam',60)
        self.assertEqual(len(h.pm_ids),60)
        self.assertTrue(set(h.pm_ids)<=set(range(81)))

if __name__=="__main__": unittest.main()

class FrozenStartupTests(unittest.TestCase):
    def test_resource_path_uses_meipass_when_frozen(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(main.sys, "_MEIPASS", tmp, create=True), patch.object(main.sys, "frozen", True, create=True):
                self.assertEqual(main.resource_path("index.html"), Path(tmp) / "index.html")
                self.assertEqual(main.resource_path("pm_katalog.py"), Path(tmp) / "pm_katalog.py")
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / "trainer.exe"
            with patch.object(main.sys, "_MEIPASS", None, create=True), patch.object(main.sys, "frozen", True, create=True), patch.object(main.sys, "executable", str(executable)):
                self.assertEqual(main.resource_path("index.html"), Path(tmp) / "index.html")

    def test_startup_failure_with_stdout_none_is_logged_and_shown(self):
        import os
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            shown = []
            class FakeTk:
                @staticmethod
                def Tk():
                    raise RuntimeError("simulierter Tk-Startfehler")
            class FakeMessages:
                @staticmethod
                def showerror(title, text): shown.append((title, text))
            with patch.dict(os.environ, {"HOME": tmp}), patch.object(main, "tk", FakeTk), \
                 patch.object(main, "messagebox", FakeMessages), patch.object(main.sys, "stdout", None):
                main.main()
            logfile = Path(tmp) / ".ipma_trainer" / "error.log"
            self.assertTrue(logfile.exists())
            self.assertIn("simulierter Tk-Startfehler", logfile.read_text(encoding="utf-8"))
            self.assertTrue(shown)
            self.assertIn(str(logfile), shown[0][1])


class TopicGroupingTests(unittest.TestCase):
    EXPECTED_LABELS = {
        "Strategie": "4.3 1. Strategie",
        "Governance Strukturen Prozesse": "4.3 2. Governance, Strukturen & Prozesse",
        "Macht Interessen": "4.3 4. Macht & Interessen",
        "Persönliche Kommunikation": "4.4 3. Persönliche Kommunikation",
        "Projektdesign": "4.5 1. Projektdesign",
        "Anforderungen Ziele": "4.5 2. Anforderungen & Ziele",
        "Leistungsumfang Lieferobjekte": "4.5 3. Leistungsumfang & Lieferobjekte",
        "Ablauf Termine": "4.5 4. Ablauf & Termine",
        "Organisation Information Dokumentation": "4.5 5. Organisation, Information & Dokumentation",
        "Kosten Finanzierung": "4.5 7. Kosten & Finanzen",
        "Ressourcen": "4.5 8. Ressourcen",
        "Planung Steuerung": "4.5 10. Planung & Steuerung",
        "Chancen Risiken": "4.5 11. Chancen & Risiken",
        "Stakeholder": "4.5 12. Stakeholder",
    }

    def test_labels_cover_all_14_internal_topics_in_order(self):
        bank = main.load_questions()
        self.assertEqual({q["topic"] for q in bank}, set(self.EXPECTED_LABELS))
        self.assertEqual([main.display_topic(k) for _, _, _, _, items in main.TOPIC_GROUPS for _, _, k in items],
                         list(self.EXPECTED_LABELS.values()))
        self.assertEqual([g[0] for g in main.TOPIC_GROUPS], ["4.3", "4.4", "4.5"])
        self.assertEqual([g[3] for g in main.TOPIC_GROUPS], ["#83aaff", "#b48cff", "#61d6a7"])

    def test_internal_keys_unchanged_and_display_only(self):
        bank = main.load_questions()
        before = {q["id"]: q["topic"] for q in bank}
        for q in bank: main.display_topic(q["topic"])
        self.assertEqual({q["id"]: q["topic"] for q in bank}, before)
        self.assertEqual(main.display_topic("Unbekannt"), "Unbekannt")
        self.assertEqual(main.display_topic("Ressourcen"), "4.5 8. Ressourcen")

    def test_group_selection_maps_to_internal_keys(self):
        self.assertIsNone(main.topics_for_selection("Alle Themen"))
        self.assertEqual(main.topics_for_selection("group:4.3"), {"Strategie", "Governance Strukturen Prozesse", "Macht Interessen"})
        self.assertEqual(main.topics_for_selection("group:4.4"), {"Persönliche Kommunikation"})
        self.assertEqual(len(main.topics_for_selection("group:4.5")), 10)
        self.assertEqual(main.topics_for_selection("Ressourcen"), {"Ressourcen"})

    def test_group_question_counts_cover_active_bank(self):
        bank = main.load_questions()
        total = sum(sum(1 for q in bank if q["topic"] in main.topics_for_selection("group:" + g[0])) for g in main.TOPIC_GROUPS)
        self.assertEqual(total, len(bank))

    def test_button_text_uses_display_labels(self):
        self.assertEqual(main.topic_button_text("Ressourcen"), "Thema: 4.5 8. Ressourcen  ▾")
        self.assertEqual(main.topic_button_text("group:4.4"), "Gruppe 4.4 People  ▾")

    def test_seed_and_group_code_unaffected_by_labels(self):
        bank = main.load_questions()
        self.assertEqual(main.seeded_questions(bank, "ABCDE", 60), main.seeded_questions(bank, "ABCDE", 60))
        self.assertTrue(all(q["topic"] in self.EXPECTED_LABELS for q in bank))
