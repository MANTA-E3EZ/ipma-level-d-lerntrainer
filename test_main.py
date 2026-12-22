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
        bank=main.load_questions(); self.assertEqual(len(bank),945); self.assertEqual(len({q['topic'] for q in bank}),28)
    def test_answer_count_labels_and_mc_bank_integrity(self):
        self.assertEqual(main.answer_count_label({"type":"multiple_choice","correct_answers":["A"]}),"Wähle 1 Antwort")
        self.assertEqual(main.answer_count_label({"type":"multiple_choice","correct_answers":["A","B"]}),"Wähle 2 Antworten")
        self.assertEqual(main.answer_count_label({"type":"open","correct_answers":["A"]}),"")
        from collections import Counter
        mc=[q for q in main.load_questions() if q["type"]=="multiple_choice"]
        self.assertEqual(len(mc),473)
        counts=Counter(len(q.get("correct_answers",[])) for q in mc)
        self.assertTrue(all(n>=1 for n in counts),f"MC-Fragen ohne korrekte Antwort: {[q['id'] for q in mc if not q.get('correct_answers')]}")
        for q in mc:
            n=len(q["correct_answers"])
            self.assertEqual(main.answer_count_label(q),f"Wähle {n} {'Antwort' if n==1 else 'Antworten'}",q['id'])
        self.assertEqual(sum(counts.values()),473)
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
        code=main.encode_code({'v':2,'mode':'learn','seed':'A2B3C','ids':list(range(945))})
        self.assertEqual(code,'A2B3C'); self.assertEqual(len(code),5); self.assertNotIn('IPMA',code)
    def test_weak_history_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'progress.json'; main.save_result('q1',False,'learn',1,0,p); main.save_result('q1',True,'learn',1,1,p); main.save_result('q2',False,'exam',1,0,p)
            data=main.read_store(p); self.assertEqual(set(main.weak_ids(data['weak'])),{'q1','q2'}); self.assertEqual(len(data['sessions']),3)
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
            Frame=Label=Widget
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
        self.assertTrue(all('answer' not in q and 'correct_answers' not in q for q in pm_katalog.QUESTIONS))

    def test_pm_catalog_separate_and_progress_file(self):
        import pm_katalog
        self.assertEqual(len(main.load_questions()),945)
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
