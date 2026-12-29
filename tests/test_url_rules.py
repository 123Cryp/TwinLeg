import json
import unittest

from _bootstrap import *


def legs():
    return {"a": m._validate_leg(json.dumps(leg_a()), None, "a"), "b": m._validate_leg(json.dumps(leg_b()), None, "b")}


class UrlRules(unittest.TestCase):
    def setUp(self):
        self.legs = legs()

    def txid(self, url, which="a"):
        return m._url_txid(url, self.legs[which])

    def test_canonical_evm_url(self):
        self.assertEqual(self.txid(evm_url()), TXA)

    def test_canonical_btc_url(self):
        self.assertEqual(self.txid(btc_url(), "b"), TXB)

    def test_http_rejected(self):
        self.assertEqual(self.txid(evm_url().replace("https", "http")), "")

    def test_credentials_rejected(self):
        self.assertEqual(self.txid(f"https://{EVM_HOST}@evil.example/api/v2/transactions/{TXA}"), "")
        self.assertEqual(self.txid(f"https://user:pw@{EVM_HOST}/api/v2/transactions/{TXA}"), "")

    def test_lookalike_hosts_rejected(self):
        self.assertEqual(self.txid(evm_url(host="x" + EVM_HOST)), "")
        self.assertEqual(self.txid(evm_url(host=EVM_HOST + ".evil.example")), "")

    def test_subdomain_does_not_match(self):
        self.assertEqual(self.txid(evm_url(host="www." + EVM_HOST)), "")

    def test_port_query_fragment_rejected(self):
        self.assertEqual(self.txid(evm_url() + "?a=1"), "")
        self.assertEqual(self.txid(evm_url() + "#x"), "")
        self.assertEqual(self.txid(f"https://{EVM_HOST}:8443/api/v2/transactions/{TXA}"), "")

    def test_uppercase_hash_rejected(self):
        self.assertEqual(self.txid(evm_url("0x" + "AB" * 32)), "")

    def test_wrong_path_rejected(self):
        self.assertEqual(self.txid(f"https://{EVM_HOST}/tx/{TXA}"), "")
        self.assertEqual(self.txid(f"https://{EVM_HOST}/api/v2/transactions/{TXA}/token-transfers"), "")
        self.assertEqual(self.txid(f"https://{EVM_HOST}/api/v2/transactions/0x12"), "")

    def test_trailing_slash_rejected(self):
        self.assertEqual(self.txid(evm_url() + "/"), "")

    def test_btc_network_prefix_must_match(self):
        self.assertEqual(self.txid(btc_url(prefix=""), "b"), "")
        self.assertEqual(self.txid(btc_url(prefix="/testnet"), "b"), "")
        self.assertEqual(self.txid(btc_url(prefix="/signet"), "b"), TXB)

    def test_btc_mainnet_has_no_prefix(self):
        leg = m._validate_leg(json.dumps(leg_b(recipient=btc_addr(2, "bc"), payer="", explorers=["mempool.space"])), None, "b")
        self.assertEqual(m._url_txid(btc_url(prefix=""), leg), TXB)
        self.assertEqual(m._url_txid(btc_url(prefix="/signet"), leg), "")

    def test_evm_url_does_not_fit_a_btc_leg(self):
        self.assertEqual(self.txid(evm_url(), "b"), "")

    def test_any_leg_txid(self):
        self.assertEqual(m._any_leg_txid(evm_url(), self.legs), TXA)
        self.assertEqual(m._any_leg_txid(btc_url(), self.legs), TXB)
        self.assertEqual(m._any_leg_txid("https://evil.example/x", self.legs), "")

    def test_garbage_does_not_raise(self):
        for url in ("", "not a url", "https://", "https://[", None, 5):
            self.assertEqual(m._url_txid(url, self.legs["a"]), "")


class SubmitEvidenceRules(unittest.TestCase):
    def setUp(self):
        self.c = make_contract()
        self.tid = open_trade(self.c)
        set_caller(PARTY_A)

    def submit(self, urls, caller=PARTY_A):
        set_caller(caller)
        return self.c.submit_evidence(self.tid, urls)

    def test_accepts_urls_of_either_leg(self):
        self.submit([evm_url(), btc_url()])
        self.assertEqual(len(trade(self.c, self.tid)["evidence_submissions"][PARTY_A.lower()]), 2)

    def test_rejects_foreign_host(self):
        with self.assertRaises(gl.vm.UserError):
            self.submit(["https://etherscan.io/tx/" + TXA])

    def test_rejects_stranger(self):
        with self.assertRaises(gl.vm.UserError):
            self.submit([evm_url()], STRANGER)

    def test_a_party_may_add_links_until_the_window_ends(self):
        self.submit([evm_url()])
        self.submit([btc_url()], PARTY_B)
        self.submit([evm_url(TXA2)])
        t = trade(self.c, self.tid)
        self.assertEqual(t["evidence_snapshot"]["source_urls"], sorted([evm_url(), evm_url(TXA2), btc_url()]))
        with self.assertRaises(gl.vm.UserError):
            self.submit([evm_url()])
        self.submit([evm_url(TXA3), evm_url("0x" + "e4" * 32)])
        with self.assertRaises(gl.vm.UserError):
            self.submit([evm_url("0x" + "e5" * 32)])
        set_now(3 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS + 1)
        with self.assertRaises(gl.vm.UserError):
            self.submit([btc_url("ef" * 32)], PARTY_B)

    def test_rejects_empty(self):
        with self.assertRaises(gl.vm.UserError):
            self.submit([])
        with self.assertRaises(gl.vm.UserError):
            self.submit(["  "])

    def test_rejects_duplicate_url(self):
        with self.assertRaises(gl.vm.UserError):
            self.submit([evm_url(), evm_url()])

    def test_one_transaction_may_be_shown_by_two_explorers(self):
        c2 = make_contract()
        tid = open_trade(c2, a=leg_a(explorers=[EVM_HOST, "eth-sepolia.etherscan.io"]), b=leg_b())
        set_caller(PARTY_A)
        c2.submit_evidence(tid, [evm_url(), evm_url(host="eth-sepolia.etherscan.io")])
        self.assertEqual(len(trade(c2, tid)["evidence_submissions"][PARTY_A.lower()]), 2)

    def test_limit_per_party(self):
        urls = [evm_url("0x" + f"{i:02x}" * 32) for i in range(5)]
        with self.assertRaises(gl.vm.UserError):
            self.submit(urls)
        self.submit(urls[:4])

    def test_rejects_long_url(self):
        c2 = make_contract()
        tid = open_trade(c2)
        set_caller(PARTY_A)
        with self.assertRaises(gl.vm.UserError):
            c2.submit_evidence(tid, [evm_url() + "/" + "a" * 400])

    def test_rejected_in_wrong_status(self):
        c2 = make_contract()
        tid = new_trade(c2)
        set_caller(PARTY_A)
        with self.assertRaises(gl.vm.UserError):
            c2.submit_evidence(tid, [evm_url()])

    def test_rejected_after_window(self):
        set_now(10 * DAY)
        with self.assertRaises(gl.vm.UserError):
            self.submit([evm_url()])

    def test_first_submission_does_not_lock(self):
        self.submit([evm_url()])
        self.assertEqual(trade(self.c, self.tid)["status"], "open")

    def test_second_submission_locks(self):
        self.submit([evm_url()])
        self.submit([btc_url()], PARTY_B)
        t = trade(self.c, self.tid)
        self.assertEqual(t["status"], "evidence_locked")
        self.assertEqual(t["evidence_snapshot"]["source_hosts"], ["base-sepolia.blockscout.com", "mempool.space"])

    def test_lock_waits_for_the_other_party(self):
        self.submit([evm_url()])
        set_caller(STRANGER)
        with self.assertRaises(gl.vm.UserError):
            self.c.lock_evidence(self.tid)
        set_now(3 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS)
        with self.assertRaises(gl.vm.UserError):
            self.c.lock_evidence(self.tid)
        set_now(3 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS + 1)
        self.c.lock_evidence(self.tid)
        self.assertEqual(trade(self.c, self.tid)["status"], "evidence_locked")

    def test_counterparty_keeps_its_whole_window(self):
        self.submit([evm_url()])
        set_now(3 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS)
        self.submit([btc_url()], PARTY_B)
        self.assertEqual(trade(self.c, self.tid)["status"], "evidence_locked")

    def test_each_submission_needs_min_hosts(self):
        c2 = make_contract()
        tid = open_trade(c2, hosts=2, a=leg_a(explorers=[EVM_HOST, "explorer.example.org"]),
                         b=leg_b(explorers=[BTC_EXPLORER, "btc.example.net/signet"]))
        set_caller(PARTY_A)
        with self.assertRaises(gl.vm.UserError):
            c2.submit_evidence(tid, [evm_url(), evm_url(TXA2)])
        c2.submit_evidence(tid, [evm_url(), evm_url(host="explorer.example.org")])

    def test_distinct_hosts_not_urls_are_counted(self):
        self.submit([evm_url(), evm_url(TXA2), evm_url(TXA3)])
        self.submit([evm_url("0x" + "e4" * 32)], PARTY_B)
        t = trade(self.c, self.tid)
        self.assertEqual(t["evidence_snapshot"]["accepted_source_count"], 1)
        self.assertEqual(len(t["evidence_snapshot"]["source_urls"]), 4)


if __name__ == "__main__":
    unittest.main()
