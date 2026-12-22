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

if __name__=='__main__':unittest.main()
