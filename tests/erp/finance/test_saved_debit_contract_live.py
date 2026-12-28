"""Opt-in, read-only contract checks against the signed-in local ERP API."""

import hashlib
import json
import os
import unittest
from decimal import Decimal
from http.client import HTTPConnection

FIN = "/api/finance/v1/"
SOURCE = os.environ.get("ERP_VERIFY_FINANCE_SOURCE_SHA256")


def get(path):
    client = HTTPConnection("127.0.0.1", 38640, timeout=45)
    try:
        client.request("GET", path)
        response = client.getresponse()
        if response.status != 200:
            raise AssertionError(f"Local ERP read failed with HTTP {response.status}")
        return json.load(response)
    finally:
        client.close()


@unittest.skipUnless(SOURCE, "Requires a running ERP and the expected local DataSource digest")
class SavedDebitContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ready = get(FIN + "ready/")
        actual = ready["data_source_uid"]
        if not (
            ready["local"] is True
            and ready["status"] == "ready"
            and ready["dependencies"]["base"] == actual
            and hashlib.sha256(actual.encode("ascii")).hexdigest() == SOURCE
            and get("/api/erp/v1/bootstrap/")["organization_environment_uid"] == actual
        ):
            raise AssertionError("Expected the pinned ready local SQLite scope")

    def test_manual_contract_is_separate_from_peers(self):
        api = get("/openapi.json")
        schemas = api["components"]["schemas"]
        paths = api["paths"]
        base = FIN + "bank-movements/{movement_uid}/"
        self.assertIn("get", paths[base + "merchant-alias/"])
        self.assertIn("put", paths[base + "merchant-alias/"])
        self.assertIn("manual_proposal", schemas["SettlementDecision"]["required"])
        self.assertIn("manual_proposal", schemas["PeerEligibility"]["required"])
        peer = schemas["PeerReview"]
        self.assertFalse(peer["additionalProperties"])
        self.assertEqual(
            set(peer["properties"]),
            {"status", "reason", "invoice_uid", "invoice_version", "can_confirm"},
        )
        self.assertIs(peer["properties"]["can_confirm"]["const"], False)
        self.assertIn("proposal_fingerprint", schemas["ManualSettlement"]["properties"])
        for name in ("AutomaticSettlement", "EligibilityQuery", "EvidenceApproval", "AliasChange"):
            self.assertFalse(schemas[name]["additionalProperties"])
            self.assertNotIn("proposal_fingerprint", schemas[name]["properties"])

    def test_retained_debit_decisions(self):
        reviewed = 0
        for account in get(FIN + "bank-accounts/")["items"]:
            page = 0
            while True:
                movements = get(
                    FIN + f"bank-movements/?bank_account_uid={account['uid']}&page_index={page}"
                )["items"]
                for row in movements:
                    if Decimal(row["signed_amount"]) < 0:
                        self.verify_debit(row)
                        reviewed += 1
                if len(movements) < 25:
                    break
                page += 1
        if not reviewed:
            self.skipTest("No retained debits on this source")
        print(f"Verified read-only decisions for {reviewed} retained debits")

    def verify_debit(self, row):
        path = FIN + f"bank-movements/{row['uid']}/"
        decision = get(path + "settlement-decision/")
        proposal = decision["manual_proposal"]
        self.assertTrue(proposal["movement_uid"] == row["uid"])
        self.assertTrue(proposal["movement_version"] == row["version"])
        self.assertTrue(Decimal(proposal["amount"]) == -Decimal(row["signed_amount"]))
        if proposal["status"] != "proposed":
            self.assertFalse(proposal["can_confirm"])
            self.assertFalse(proposal["proposal_fingerprint"])
            self.assertFalse(proposal["payment_choice"])
            self.assertFalse(proposal["allocations"])
        if proposal["status"] not in ("draft", "proposed"):
            return
        self.assertFalse(decision["eligible"])
        self.assertFalse(decision["payment_uid"])
        self.assertTrue(decision["identity"]["decision"] == "verified")
        if proposal["alias_uid"]:
            alias = get(path + "merchant-alias/")
            self.assertTrue(alias == decision["identity"]["merchant_alias"])
            self.assertTrue(alias["decision"] == "verified")
            self.assertTrue(alias["version"] == proposal["alias_version"])
            self.assertTrue(alias["canonical_party_uid"] == proposal["party_uid"])
        bill = get(FIN + f"invoices/{proposal['invoice_uid']}/")
        self.assertTrue(bill["version"] == proposal["invoice_version"])
        self.assertTrue(bill["party_uid"] == proposal["party_uid"] == decision["party_uid"])
        self.assertTrue(bill["operating_company_uid"] == decision["operating_company_uid"])
        self.assertTrue(bill["currency_code"] == proposal["currency_code"])
        self.assertTrue(bill["document_date"] <= proposal["booking_date"])
        self.assertTrue(
            Decimal(bill["total"]) == Decimal(bill["remaining"]) == Decimal(proposal["amount"])
        )
        self.assertTrue(get(path + "settlement-decision/")["manual_proposal"] == proposal)
        if proposal["status"] == "draft":
            self.assertTrue(bill["state"] == "draft" and proposal["reason"] == "posting_required")
        else:
            self.assertTrue(bill["state"] == "posted")
            self.assertTrue(proposal["reason"] == "payment_proof_missing")
            self.assertTrue(len(proposal["proposal_fingerprint"]) == 64)
            self.assertTrue(proposal["payment_choice"]["mode"] in ("create", "use_existing"))
            self.assertTrue(len(proposal["allocations"]) == 1)
            item = proposal["allocations"][0]
            self.assertTrue(item["invoice_uid"] == bill["uid"])
            self.assertTrue(item["expected_version"] == bill["version"])
            self.assertTrue(item["amount"] == proposal["amount"])


if __name__ == "__main__":
    unittest.main()
