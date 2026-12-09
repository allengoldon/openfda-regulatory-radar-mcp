import json
import unittest
from datetime import datetime, timezone

from src.engine import RadarEngine
from src.models import RadarConfig
from src.sources import (
    OPENFDA_DEVICE_510K_URL,
    OPENFDA_DEVICE_RECALL_URL,
    OPENFDA_DRUG_ENFORCEMENT_URL,
    normalize_device_510k_record,
    normalize_device_recall_record,
    normalize_drug_enforcement_record,
)


class _StubFetcher:
    def __init__(self, responses):
        self.responses = responses
        self.requested_urls = []

    def get_json(self, url: str):
        self.requested_urls.append(url)
        if "device/recall.json" in url:
            return self.responses.get("device_recall", {"results": []})
        if "device/510k.json" in url:
            if "K243861" in url and "crosslink_510k" in self.responses:
                return self.responses["crosslink_510k"]
            return self.responses.get("device_510k", {"results": []})
        if "drug/enforcement.json" in url:
            return self.responses.get("drug_enforcement", {"results": []})
        return {"results": []}


class SourcesAndEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)
        self.sample_device_recall = {
            "cfres_id": "223559",
            "product_res_number": "Z-0528-2027",
            "event_date_initiated": "2026-11-26",
            "event_date_posted": "2026-12-05",
            "recall_status": "Open, Classified",
            "product_code": "BTM",
            "k_numbers": ["K243861"],
            "product_description": "Infusion Pump Bag-Valve Resuscitator. Contact qa@example-med.com or 800-555-0199.",
            "recalling_firm": "Compact Medical Inc.",
            "address_1": "525 Secret Street",
            "postal_code": "46225",
            "additional_info_contact": "Jane Doe\n1-757-555-1234",
            "reason_for_recall": "Risk of hypoxia and serious injury; stop use and remove from service.",
            "action": "Removal - Stop use and remove from service. Call Mr. John Smith at 800-555-0144.",
            "distribution_pattern": "Nationwide US distribution",
            "product_quantity": "8448 units",
            "root_cause_description": "Process control",
            "openfda": {
                "device_name": "Manual Emergency Ventilator",
                "device_class": "2",
                "regulation_number": "868.5915",
                "medical_specialty_description": "Anesthesiology",
                "registration_number": ["100001", "100002"],
            },
        }
        self.sample_510k = {
            "k_number": "K263887",
            "applicant": "Blue Belt Technologies, Inc.",
            "contact": "Miriam Wilcox",
            "address_1": "2875 Railroad St",
            "zip_code": "15222",
            "device_name": "Smart Infusion Pump Navigation System",
            "decision_date": "2026-12-04",
            "date_received": "2026-10-30",
            "decision_description": "Substantially Equivalent",
            "clearance_type": "Special",
            "advisory_committee_description": "General Hospital",
            "product_code": "BTM",
            "expedited_review_flag": "Y",
            "third_party_flag": "N",
            "city": "Pittsburgh",
            "state": "PA",
            "country_code": "US",
            "openfda": {
                "device_class": "2",
                "regulation_number": "880.5725",
            },
        }
        self.sample_510k_crosslink = {
            "results": [
                {
                    "k_number": "K243861",
                    "applicant": "Compact Medical Inc.",
                    "contact": "Private Contact",
                    "device_name": "Compact Resuscitator K243861",
                    "decision_date": "2025-05-01",
                    "decision_description": "Substantially Equivalent",
                    "clearance_type": "Traditional",
                    "product_code": "BTM",
                    "openfda": {"device_class": "2"},
                }
            ]
        }
        self.sample_drug_enforcement = {
            "recall_number": "D-0194-2027",
            "event_id": "100387",
            "status": "Ongoing",
            "classification": "Class I",
            "recalling_firm": "Breckenridge Pharmaceutical, Inc.",
            "address_1": "200 Connell Dr",
            "postal_code": "07922",
            "product_description": "Infusion Sterile Solution 60 mg, contact safety@pharma.example",
            "reason_for_recall": "Lack of sterility assurance in finished sterile vials.",
            "voluntary_mandated": "Voluntary: Firm initiated",
            "initial_firm_notification": "Letter",
            "distribution_pattern": "Nationwide within the United States",
            "product_quantity": "2400 vials",
            "recall_initiation_date": "20261128",
            "report_date": "20261206",
            "openfda": {
                "brand_name": ["Sterile Infuse"],
                "generic_name": ["Propranolol"],
                "application_number": ["ANDA078910"],
                "product_ndc": ["51991-817-01"],
            },
        }

    def test_zero_pii_scrubbing_across_all_three_sources(self) -> None:
        rec_dev = normalize_device_recall_record(self.sample_device_recall)
        self.assertIsNotNone(rec_dev)
        d_dev = json.dumps(rec_dev.to_dict())
        for pii in ("Jane Doe", "757-555-1234", "qa@example-med.com", "800-555-0199", "Mr. John Smith", "525 Secret Street", "46225"):
            self.assertNotIn(pii, d_dev)
        self.assertIn("[REDACTED_EMAIL]", d_dev)
        self.assertIn("[REDACTED_PHONE]", d_dev)
        self.assertIn("[REDACTED_CONTACT]", d_dev)
        self.assertEqual(rec_dev.recall_class, "Class I")
        self.assertEqual(rec_dev.classification_source, "inferred_device_recall_signal")

        rec_510k = normalize_device_510k_record(self.sample_510k)
        self.assertIsNotNone(rec_510k)
        d_510k = json.dumps(rec_510k.to_dict())
        for pii in ("Miriam Wilcox", "2875 Railroad St", "15222"):
            self.assertNotIn(pii, d_510k)

        rec_drug = normalize_drug_enforcement_record(self.sample_drug_enforcement)
        self.assertIsNotNone(rec_drug)
        d_drug = json.dumps(rec_drug.to_dict())
        for pii in ("safety@pharma.example", "200 Connell Dr", "07922"):
            self.assertNotIn(pii, d_drug)
        self.assertEqual(rec_drug.recall_class, "Class I")
        self.assertEqual(rec_drug.classification_source, "official_fda")

    def test_engine_orchestration_crosslink_scoring_and_brief(self) -> None:
        fetcher = _StubFetcher(
            {
                "device_recall": {"meta": {"results": {"total": 2}}, "results": [self.sample_device_recall, self.sample_device_recall]},
                "device_510k": {"meta": {"results": {"total": 1}}, "results": [self.sample_510k]},
                "drug_enforcement": {"meta": {"results": {"total": 1}}, "results": [self.sample_drug_enforcement]},
                "crosslink_510k": self.sample_510k_crosslink,
            }
        )
        engine = RadarEngine(fetcher=fetcher, now_fn=lambda: self.now)
        cfg = RadarConfig.from_input(
            {
                "query": "infusion",
                "recallClasses": ["Class I", "Class II"],
                "lookbackDays": 90,
                "crosslink510k": True,
                "max510kCrosslinks": 5,
            }
        )
        res = engine.run(cfg)
        self.assertEqual(res.total_scanned, 4)
        self.assertEqual(res.total_matched, 4)
        # Duplicate device recall collapsed
        self.assertEqual(res.total_deduplicated, 3)
        self.assertEqual(res.total_returned, 3)
        self.assertEqual(res.crosslinks_fetched, 1)
        # K263887 shares product_code BTM with recalled device Z-0528-2027
        self.assertEqual(res.cross_risk_alerts, 1)

        by_id = {s.record_id: s for s in res.signals}
        self.assertGreaterEqual(by_id["D-0194-2027"].regulatory_urgency_score, 85.0)
        self.assertEqual(by_id["D-0194-2027"].urgency_tier, "critical")
        self.assertEqual(len(by_id["Z-0528-2027"].linked_510k_clearances), 1)
        self.assertTrue(by_id["K263887"].recall_cross_risk_flag)

        # Verify brief & billing
        self.assertIn("FDA_REGULATORY_BRIEF.md", res.markdown_brief)
        self.assertIn("RECALL PRODUCT-CODE / K-NUMBER OVERLAP", res.markdown_brief)
        self.assertIn("https://apify.com/devpulse_labs", res.markdown_brief)
        self.assertIn("https://havsoul.gumroad.com/l/mcp-production-starter-kit", res.markdown_brief)
        # Expected billing: start(5000) + 3*query(30000) + 1*crosslink(5000) + 3*emitted(9000) = 49000 micro-USD
        self.assertEqual(res.billing["total_micro_usd"], 49_000)

        # Verify all 3 official endpoints were targeted
        self.assertTrue(any(OPENFDA_DEVICE_RECALL_URL in u for u in fetcher.requested_urls))
        self.assertTrue(any(OPENFDA_DEVICE_510K_URL in u for u in fetcher.requested_urls))
        self.assertTrue(any(OPENFDA_DRUG_ENFORCEMENT_URL in u for u in fetcher.requested_urls))


if __name__ == "__main__":
    unittest.main()
