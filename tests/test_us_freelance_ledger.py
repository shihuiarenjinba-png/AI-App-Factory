import csv,importlib.util,json,sqlite3,sys,tempfile,unittest
from pathlib import Path
PRODUCT=Path(__file__).resolve().parents[1]/"products"/"us-freelance-ledger"
MAIN=PRODUCT/"main.py"
P=PRODUCT/"core.py";S=importlib.util.spec_from_file_location("usfl_factory",P);m=importlib.util.module_from_spec(S);sys.modules[S.name]=m;S.loader.exec_module(m)
class T(unittest.TestCase):
 def test_us_only_contract(self):
  self.assertEqual(m.METHODS,("cash",))
  with tempfile.TemporaryDirectory() as d:
   path=Path(d)/"x.db"
   s=m.Store(path,"cash");s.add("2026-10-31","expense","12.50","Supplies")
   self.assertEqual(s.monthly(2026,10)["expense"],1250)
   with self.assertRaisesRegex(m.LedgerError,"cash-basis"):
    m.Store(Path(d)/"unsupported.db","accrual")
   self.assertFalse((Path(d)/"unsupported.db").exists())
   with self.assertRaises(m.LedgerError):
    s.set_accounting_method("accrual")
   s.close()
 def test_us_category_suggestion(self):
  x=m.suggest_category("Verizon business phone and internet","expense")
  self.assertTrue(x);self.assertEqual(x[0]["category"],"Utilities")
 def test_annual_net(self):
  with tempfile.TemporaryDirectory() as d:
   s=m.Store(Path(d)/"x.db");s.add("2026-01-01","income","100.00","Business income");s.add("2026-02-01","expense","25.00","Supplies");self.assertEqual(s.annual_summary(2026)["net"],7500);s.close()
 def test_review_rules(self):
  self.assertTrue(m.review_requirements("Meals - review"))
  self.assertTrue(m.review_requirements("Car and truck expenses - review"))
  self.assertTrue(m.review_requirements("Business use of home - review"))
  x=m.suggest_category("business vehicle mileage log","expense")
  self.assertTrue(x);self.assertTrue(x[0]["requires_review"])
 def test_ambiguous_or_substring_suggestions_fail_closed(self):
  self.assertEqual(m.suggest_category("carpet repair", "expense")[0]["category"], "Repairs and maintenance")
  self.assertEqual(m.suggest_category("gas bill", "expense"), [])
  self.assertEqual(m.suggest_category("car mileage", "expense")[0]["category"], "Car and truck expenses - review")
  self.assertEqual(m.suggest_category("hotel meal", "expense"), [])
  self.assertEqual(m.suggest_category("unknown memo", "expense"), [])
 def test_inventory_review_and_amount_boundaries(self):
  x=m.suggest_category("inventory goods for resale", "expense")
  self.assertEqual(x[0]["category"], "Inventory / COGS - review")
  self.assertTrue(x[0]["requires_review"])
  for amount in ["0.001", "0.004", "999999999999999999999.00", "NaN", "Infinity"]:
   with self.subTest(amount=amount),self.assertRaises(m.LedgerError):m.usd_to_cents(amount)
  self.assertEqual(m.usd_to_cents("0.005"), 1)
 def test_us_compliance_evidence_gate(self):
  p=Path(__file__).resolve().parents[1]/"products"/"us-freelance-ledger"
  scope=json.loads((p/"market-scope.json").read_text(encoding="utf-8"))
  evidence=(p/"US_COMPLIANCE_SCOPE.md").read_text(encoding="utf-8")
  self.assertEqual(scope["store_markets"],["US"])
  self.assertFalse(scope["cross_market_sale"])
  self.assertFalse(scope["tax_filing"])
  self.assertFalse(scope["compliance_claim"])
  self.assertIn("COMPLIANCE_HOLD",evidence)
  self.assertIn("Form 3115",evidence)
  self.assertIn("Cash versus accrual",evidence)
 def test_existing_accrual_book_is_held_without_mutation(self):
  with tempfile.TemporaryDirectory() as d:
   path=Path(d)/"legacy-accrual.sqlite3"
   conn=sqlite3.connect(path)
   try:
    conn.execute("CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
    conn.execute("INSERT INTO meta VALUES('accounting_method','accrual')")
    conn.execute("CREATE TABLE transactions(id INTEGER PRIMARY KEY,txn_date TEXT,kind TEXT,amount_cents INTEGER,category TEXT)")
    conn.execute("INSERT INTO transactions VALUES(1,'2026-01-05','income',10000,'Business income')")
    conn.commit()
   finally:
    conn.close()
   before=path.read_bytes()
   with self.assertRaisesRegex(m.LedgerError,"REVIEW REQUIRED"):
    m.Store(path)
   self.assertEqual(path.read_bytes(),before)
   conn=sqlite3.connect(path)
   try:
    self.assertEqual(conn.execute("SELECT value FROM meta WHERE key='accounting_method'").fetchone()[0],"accrual")
    self.assertEqual(conn.execute("SELECT amount_cents FROM transactions WHERE id=1").fetchone()[0],10000)
   finally:
    conn.close()

 def test_unmarked_existing_book_with_transactions_is_held(self):
  with tempfile.TemporaryDirectory() as d:
   path=Path(d)/"legacy-unmarked.sqlite3"
   conn=sqlite3.connect(path)
   try:
    conn.execute("CREATE TABLE transactions(id INTEGER PRIMARY KEY,txn_date TEXT,kind TEXT,amount_cents INTEGER,category TEXT)")
    conn.execute("INSERT INTO transactions VALUES(1,'2026-01-05','income',10000,'Business income')")
    conn.commit()
   finally:
    conn.close()
   before=path.read_bytes()
   with self.assertRaisesRegex(m.LedgerError,"no verified accounting-basis marker"):
    m.Store(path)
   self.assertEqual(path.read_bytes(),before)

 def test_cash_basis_reports_and_csv_use_cash_received_paid_date(self):
  with tempfile.TemporaryDirectory() as d:
   s=m.Store(Path(d)/"cash.sqlite3")
   s.add("2026-01-05","income","100.00","Business income")
   s.add("2026-02-10","expense","25.00","Supplies")
   self.assertEqual(s.monthly(2026,1)["income"],10000)
   self.assertEqual(s.monthly(2026,2)["expense"],2500)
   self.assertEqual(s.annual_summary(2026)["net"],7500)
   out=s.export_csv(Path(d)/"ledger.csv")
   with out.open(encoding="utf-8-sig",newline="") as f:
    rows=list(csv.DictReader(f))
   self.assertEqual([r["cash_date"] for r in rows],["2026-01-05","2026-02-10"])
   self.assertEqual({r["accounting_basis"] for r in rows},{"cash basis"})
   s.close()

 def test_first_use_ui_is_explicitly_cash_basis_only(self):
  source=MAIN.read_text(encoding="utf-8")
  for phrase in ("CASH-BASIS BOOKKEEPING ONLY","Cash basis only","Cash received / paid date","No accrual, A/R or A/P accounting"):
   self.assertIn(phrase,source)
  self.assertNotIn("values=METHODS",source)
  self.assertNotIn("def change_method",source)

if __name__=="__main__":unittest.main()
