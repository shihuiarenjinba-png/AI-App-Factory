"""Source-versioned 2026 tax-year reference fixture checks; no tax calculation."""
import json
import unittest
from pathlib import Path
from urllib.parse import urlsplit

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "tax_year_rules_2026.json"
FIXTURE = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


class TaxYearReferenceFixture2026Tests(unittest.TestCase):
    def test_fixture_is_reference_only_and_review_required(self):
        self.assertEqual(FIXTURE["fixture_id"], "jp-us-asset-tax-year-2026")
        self.assertEqual(FIXTURE["retrieved_on"], "2026-12-01")
        self.assertEqual(FIXTURE["status"], "REFERENCE_ONLY_REVIEW_REQUIRED")
        self.assertIs(FIXTURE["auto_apply"], False)
        self.assertIs(FIXTURE["product_code_consumption"], False)
        self.assertIs(FIXTURE["cross_jurisdiction_guard"]["no_currency_conversion"], True)
        self.assertIs(FIXTURE["cross_jurisdiction_guard"]["no_rule_inheritance_between_jurisdictions"], True)

    def test_all_sources_are_official_https_and_each_rule_requires_review(self):
        for jurisdiction, section in FIXTURE["jurisdictions"].items():
            for rule in section["rules"]:
                source = rule["source"]
                parsed = urlsplit(source["url"])
                with self.subTest(jurisdiction=jurisdiction, rule=rule["rule_id"]):
                    self.assertEqual(parsed.scheme, "https")
                    host = (parsed.hostname or "").lower()
                    if jurisdiction.startswith("US-"):
                        self.assertIn(host, {"irs.gov", "www.irs.gov"})
                    else:
                        self.assertEqual(host, "www.nta.go.jp")
                    self.assertTrue(rule["review_required"])
                    self.assertFalse(rule["auto_apply"])

    def test_us_2026_section179_values_and_tax_year_basis(self):
        section = FIXTURE["jurisdictions"]["US-FEDERAL"]
        rule = next(x for x in section["rules"] if x["rule_id"] == "us.section179.2026")
        self.assertEqual(section["tax_year"], 2026)
        self.assertEqual(rule["tax_year_basis"], "taxable years beginning in 2026")
        self.assertEqual(rule["maximum_expense_usd"], 2_560_000)
        self.assertEqual(rule["phaseout_threshold_usd"], 4_090_000)
        self.assertEqual(rule["sport_utility_vehicle_cost_cap_usd"], 32_000)
        self.assertEqual(rule["source"]["published_at"], "2025-11-03")
        self.assertEqual(rule["source_revision_year"], 2025)
        self.assertEqual(rule["published_at"], "2025-11-03")
        self.assertEqual(rule["status"], "FINAL")
        self.assertEqual(rule["source"]["source_id"], "irs.rev-proc-2025-32")
        self.assertEqual(rule["source"]["source_revision_year"], 2025)
        self.assertEqual(rule["source"]["source_section"], "Rev. Proc. 2025-32, §4.24 (2026 adjusted items)")

    def test_us_bonus_depreciation_is_qualified_property_not_universal(self):
        rule = next(
            x for x in FIXTURE["jurisdictions"]["US-FEDERAL"]["rules"]
            if x["rule_id"] == "us.special_depreciation.qualified_property.after_2025-01-19"
        )
        self.assertEqual(rule["acquired_after"], "2025-01-19")
        self.assertEqual(rule["placed_in_service_after"], "2025-01-19")
        self.assertEqual(rule["allowance_percent"], 100)
        self.assertTrue(rule["election_out_allowed"])
        self.assertEqual(rule["first_tax_year_ending_after_2025_01_19_election_percent"], 40)
        self.assertEqual(rule["long_production_period_or_certain_aircraft_election_percent"], 60)
        self.assertIn("not a general 2026 default rate", rule["note"])
        self.assertEqual(rule["source"]["edition"], "2025")
        self.assertEqual(rule["source_revision_year"], 2025)
        self.assertIsNone(rule["published_at"])
        self.assertIsNone(rule["source"]["published_at"])
        self.assertEqual(rule["source"]["source_id"], "irs.pub946-2025")
        self.assertEqual(rule["source"]["retrieval_metadata"]["downloads_directory_date"], "2026-03-13")
        self.assertEqual(rule["source"]["retrieval_metadata"]["filename"], "p946--2025.pdf")
        self.assertIn("not an official publication date", rule["source"]["retrieval_metadata"]["note"])
        self.assertEqual(rule["status"], "PARTIAL")

    def test_each_rule_and_source_has_explicit_version_and_effective_metadata(self):
        required = (
            "jurisdiction", "tax_year", "source_id", "source_revision_year",
            "published_at", "effective_from", "effective_through",
            "source_scope", "applicable_section", "status",
        )
        registry = FIXTURE["source_registry"]
        for jurisdiction, section in FIXTURE["jurisdictions"].items():
            for rule in section["rules"]:
                with self.subTest(rule=rule["rule_id"]):
                    for field in required:
                        self.assertIn(field, rule)
                    self.assertEqual(rule["jurisdiction"], jurisdiction)
                    self.assertEqual(rule["tax_year"], section["tax_year"])
                    self.assertIn(rule["status"], {"FINAL", "PARTIAL", "DRAFT"})
                    source = registry[rule["source_id"]]
                    for field in required:
                        self.assertIn(field, source)
                    self.assertEqual(source["jurisdiction"], rule["jurisdiction"])
                    self.assertEqual(source["tax_year"], rule["tax_year"])
                    self.assertEqual(source["source_revision_year"], rule["source_revision_year"])
                    self.assertEqual(source["published_at"], rule["published_at"])
                    self.assertEqual(source["status"], rule["source"]["status"])

        for source_id, source in registry.items():
            with self.subTest(source_id=source_id):
                self.assertEqual(source["source_id"], source_id)
                for field in required:
                    self.assertIn(field, source)
                self.assertIn(source["status"], {"FINAL", "PARTIAL", "DRAFT"})
                self.assertIsInstance(source["source_revision_year"], int)
                self.assertTrue(source["source_scope"].strip())
                self.assertTrue(source["applicable_section"].strip())
                self.assertTrue(source["url"].startswith("https://"))
                if source["published_at"] is not None:
                    self.assertRegex(source["published_at"], r"^\d{4}-\d{2}-\d{2}$")

    def test_download_directory_and_nta_as_of_dates_are_not_publication_dates(self):
        pub = FIXTURE["source_registry"]["irs.pub946-2025"]
        self.assertEqual(pub["source_revision_year"], 2025)
        self.assertIsNone(pub["published_at"])
        self.assertEqual(pub["retrieval_metadata"]["downloads_directory_date"], "2026-03-13")
        self.assertEqual(pub["document_cover_date"], "2026-03-13")
        self.assertIn("Date printed on the official PDF cover", pub["document_date_type"])
        self.assertIsNone(pub["published_at"])
        nta = FIXTURE["source_registry"]["nta.no2100-2026"]
        self.assertEqual(nta["source_revision_year"], 2026)
        self.assertEqual(nta["source_as_of_date"], "2026-04-01")
        self.assertIsNone(nta["published_at"])
        self.assertNotEqual(nta["source_as_of_date"], nta["published_at"])

    def test_2026_irs_draft_form_stays_draft_and_is_not_a_rule_source(self):
        draft = FIXTURE["source_registry"]["irs.form4562-2026-draft"]
        self.assertEqual(draft["source_revision_year"], 2026)
        self.assertEqual(draft["tax_year"], 2026)
        self.assertIsNone(draft["published_at"])
        self.assertEqual(draft["status"], "DRAFT")
        self.assertIn("DRAFT—NOT FOR FILING", draft["source_scope"])
        used_source_ids = {
            rule["source_id"]
            for section in FIXTURE["jurisdictions"].values()
            for rule in section["rules"]
        }
        self.assertNotIn("irs.form4562-2026-draft", used_source_ids)

    def test_2025_draft_instructions_remain_draft_and_are_distinct_from_final_page(self):
        draft = FIXTURE["source_registry"]["irs.instructions-form4562-2025-draft"]
        final = FIXTURE["source_registry"]["irs.instructions-form4562-2025-final"]
        self.assertEqual(draft["status"], "DRAFT")
        self.assertEqual(final["status"], "FINAL")
        self.assertEqual(draft["source_revision_year"], 2025)
        self.assertEqual(final["source_revision_year"], 2025)
        self.assertEqual(draft["superseded_by"], final["source_id"])

    def test_japan_2026_acquisition_date_cutover_is_strict_and_non_overlapping(self):
        rules = FIXTURE["jurisdictions"]["JP-INDIVIDUAL-INCOME-TAX"]["rules"]
        before = next(x for x in rules if x["rule_id"].endswith("pre_cutover"))
        after = next(x for x in rules if x["rule_id"].endswith("post_cutover"))
        self.assertEqual(before["acquisition_date_through"], "2026-03-31")
        self.assertEqual(before["effective_from"], "2006-04-01")
        self.assertEqual(before["effective_through"], "2026-03-31")
        self.assertEqual(after["acquisition_date_from"], "2026-04-01")
        self.assertEqual(after["effective_from"], "2026-04-01")
        self.assertEqual(after["effective_through"], "2029-03-31")
        self.assertEqual(before["status"], "FINAL")
        self.assertEqual(after["status"], "FINAL")
        self.assertEqual(before["eligible_cost_max_exclusive_jpy"], 300_000)
        self.assertEqual(after["eligible_cost_max_exclusive_jpy"], 400_000)
        self.assertEqual(before["annual_aggregate_cap_jpy"], 3_000_000)
        self.assertEqual(after["annual_aggregate_cap_jpy"], 3_000_000)
        self.assertTrue(before["blue_return_required"])
        self.assertTrue(after["blue_return_required"])
        self.assertTrue(before["exclude_if_three_year_pooled_asset_rule_applied"])
        self.assertTrue(after["exclude_if_three_year_pooled_asset_rule_applied"])

    def test_japan_common_conditions_apply_to_both_cutover_windows(self):
        rules = FIXTURE["jurisdictions"]["JP-INDIVIDUAL-INCOME-TAX"]["rules"]
        for rule in rules:
            with self.subTest(rule=rule["rule_id"]):
                self.assertIn("tax-inclusive cost", rule["cost_tax_inclusion_rule"])
                self.assertIn("on or after 2022-04-01", rule["lending_asset_exclusion"])
                self.assertIn("principal business", rule["lending_asset_exclusion"])
                self.assertIn("注3・注4・注5", rule["source"]["source_note"])

    def test_jurisdiction_currency_and_tax_scope_are_not_mixed(self):
        guard = FIXTURE["cross_jurisdiction_guard"]
        self.assertEqual(guard["currency_by_jurisdiction"]["US-FEDERAL"], "USD")
        self.assertEqual(guard["currency_by_jurisdiction"]["JP-INDIVIDUAL-INCOME-TAX"], "JPY")
        self.assertIn("not state sales tax", FIXTURE["jurisdictions"]["US-FEDERAL"]["tax_scope"])
        self.assertIn("individual income tax", FIXTURE["jurisdictions"]["JP-INDIVIDUAL-INCOME-TAX"]["tax_scope"])


    def test_irs_rev_proc_2026_32_is_procedural_not_a_depreciation_rule(self):
        source_id = "irs.rev-proc-2026-32"
        source = FIXTURE["source_registry"][source_id]
        self.assertEqual(source["jurisdiction"], "US-FEDERAL")
        self.assertEqual(source["tax_year"], 2026)
        self.assertEqual(source["source_revision_year"], 2026)
        self.assertEqual(source["published_at"], "2026-09-21")
        self.assertEqual(source["effective_from"], "2026-09-05")
        self.assertIsNone(source["effective_through"])
        self.assertEqual(source["status"], "FINAL")
        self.assertIn("§174", source["source_scope"])
        self.assertIn("174A", source["source_scope"])
        self.assertIn("§460(e)", source["source_scope"])
        self.assertIn("not a depreciation or Section 179 rate rule", source["source_scope"])
        self.assertIn("Form 3115 filing date", source["tax_year_basis"])
        transition = source["transition_rule"]
        self.assertEqual(transition["duplicate_copy_filed_on_or_before"], "2026-11-15")
        self.assertEqual(transition["status_at_retrieval"], "FILING_CUTOFF_CLOSED")
        self.assertTrue(transition["modified_procedure_requires_resubmission"])
        self.assertTrue(transition["not_a_general_filing_extension"])
        self.assertIn("but not both", transition["choice"])
        conditions = transition["choice_eligibility_conditions"]
        self.assertIn("continue to be eligible", conditions)
        self.assertIn("must not yet have filed", conditions)
        self.assertIn("timely filed (including extensions)", conditions)
        self.assertIn("year of change", conditions)

        # Section 6.03 is a separate, case-dependent conversion path for
        # Form 3115 filings already pending under the non-automatic procedure.
        pending = source["pending_nonautomatic_conversion"]
        self.assertIn("before 2026-09-21", pending["applies_to"])
        self.assertIn("pending with the IRS National Office on 2026-09-21", pending["applies_to"])
        self.assertIn("if otherwise eligible", pending["conversion"])
        deadline = pending["notification_deadline"]
        self.assertEqual(deadline["fixed_date"], "2026-10-21")
        self.assertEqual(deadline["status_at_retrieval"], "CASE_DEPENDENT")
        self.assertIn("later of", deadline["rule"])
        resubmission = pending["resubmission"]
        self.assertTrue(resubmission["required"])
        self.assertTrue(resubmission["acknowledgement_letter_must_be_attached"])
        self.assertFalse(resubmission["original_form_3115_deadline_extended"])
        self.assertIn("30 calendar days", resubmission["deadline"])
        self.assertTrue(pending["not_a_general_filing_extension"])
        self.assertIn("§6.03", pending["applicable_section"])

        used_source_ids = {
            rule["source_id"]
            for section in FIXTURE["jurisdictions"].values()
            for rule in section["rules"]
        }
        self.assertNotIn(source_id, used_source_ids)
        self.assertEqual(len(FIXTURE["jurisdictions"]["US-FEDERAL"]["rules"]), 2)


if __name__ == "__main__":
    unittest.main()
