import json
import unittest
from unittest.mock import patch

from _bootstrap import *

URLS = [evm_url(), btc_url()]
ALT = "explorer.example.org"
CUTOFF = 3 * HOUR
WINDOW_END = CUTOFF + TwinLeg.EVIDENCE_WINDOW_SECONDS
PROBE = btc_url("0" * 64)


class HttpError(Exception):
    def __init__(self, status):
        super().__init__("WEBPAGE_LOAD_FAILED")
        self.ctx = {"status": status}


def locked(**kw):
    c = make_contract()
    tid = open_trade(c, **kw)
    lock_with(c, tid, URLS)
    return c, tid


def outcome(c, tid, b_page, at, extra=None):
    return json.loads(resolve(c, tid, {evm_url(): evm_tx(at=HOUR), btc_url(): b_page, **(extra or {})}, at))["tier1_outcome"]


class NonPayerCannotVoidABreach(unittest.TestCase):
    def test_link_to_a_transaction_that_does_not_exist(self):
        for page in (HttpError(404), HttpError(422), "Transaction not found", '{"message":"Not found"}'):
            c, tid = locked()
            self.assertEqual(outcome(c, tid, page, WINDOW_END + 1), "BREACHED_B")

    def test_status_is_read_from_a_plain_request_when_the_error_has_none(self):
        class Reply:
            status = 404
        c, tid = locked()
        with patch.object(type(gl.nondet.web), "get", lambda *a, **k: Reply(), create=True):
            self.assertEqual(outcome(c, tid, RuntimeError("x"), WINDOW_END + 1), "BREACHED_B")

    def test_link_that_never_loads_on_a_working_explorer(self):
        c, tid = locked()
        works = {PROBE: "Transaction not found"}
        limit = WINDOW_END + TwinLeg.RESOLUTION_TIMEOUT_SECONDS
        with self.assertRaises(gl.vm.UserError):
            outcome(c, tid, HttpError(500), limit, works)
        set_now(limit + 1)
        with self.assertRaises(gl.vm.UserError):
            c.expire_unresolved(tid)
        self.assertEqual(outcome(c, tid, HttpError(500), limit + 1, works), "BREACHED_B")

    def test_link_to_a_huge_unrelated_transaction(self):
        outs = tuple(("tb1q" + format(i, "038d"), 5) for i in range(300))
        senders = tuple("tb1q" + format(900 + i, "038d") for i in range(300))
        big = btc_tx(outs=outs, frm=senders)
        c, tid = locked()
        with FakeWeb({evm_url(): evm_tx(at=HOUR), btc_url(): big}):
            r = m._fetch_judge(URLS, trade(c, tid)["legs"], iso(0), 0, "t")
        self.assertTrue(m._tier1_agree(r, r))
        self.assertEqual(outcome(c, tid, big, WINDOW_END + 1), "BREACHED_B")

    def test_silence_or_one_host_with_two_required(self):
        c = make_contract()
        a = leg_a(explorers=[EVM_HOST, ALT])
        b = leg_b(explorers=[BTC_EXPLORER, "btc.example.net/signet"])
        tid = open_trade(c, hosts=2, a=a, b=b)
        set_caller(PARTY_A)
        c.submit_evidence(tid, [evm_url(), evm_url(host=ALT)])
        set_now(WINDOW_END + 1)
        c.lock_evidence(tid)
        pages = {evm_url(): evm_tx(at=HOUR), evm_url(host=ALT): evm_tx(at=HOUR)}
        t = json.loads(resolve(c, tid, pages, WINDOW_END + 2))
        self.assertEqual(t["tier1_outcome"], "BREACHED_B")


class HonestPayerIsNotHurt(unittest.TestCase):
    def test_an_explorer_that_stays_down_never_makes_a_breach(self):
        c, tid = locked()
        last = WINDOW_END + 2 * TwinLeg.RESOLUTION_TIMEOUT_SECONDS
        for at in (WINDOW_END + 1, WINDOW_END + TwinLeg.RESOLUTION_TIMEOUT_SECONDS + 1, last + 5):
            with self.assertRaises(gl.vm.UserError):
                outcome(c, tid, HttpError(503), at)
        set_now(last + 6)
        c.expire_unresolved(tid)
        self.assertEqual(trade(c, tid)["final_outcome"], "UNDETERMINED")

    def test_outage_or_rate_limit_is_not_a_missing_payment(self):
        for page in ("Too many requests", "<html>Just a moment</html>", HttpError(429), HttpError(503), "", RuntimeError("x")):
            c, tid = locked()
            with self.assertRaises(gl.vm.UserError):
                outcome(c, tid, page, WINDOW_END + 60)
            self.assertEqual(trade(c, tid)["status"], "evidence_locked")
            self.assertEqual(outcome(c, tid, btc_tx(at=2 * HOUR), WINDOW_END + 120), "COMPLETED")

    def test_explorer_lag_right_after_the_deadline(self):
        for page in ("Transaction not found", btc_tx(confirmed=False)):
            c, tid = locked()
            with self.assertRaises(gl.vm.UserError):
                outcome(c, tid, page, CUTOFF + 1)
            self.assertEqual(outcome(c, tid, btc_tx(at=CUTOFF - 5), CUTOFF + 60), "COMPLETED")

    def test_payment_inside_a_large_batch(self):
        outs = tuple(("tb1q" + format(i, "038d"), 5) for i in range(700)) + ((B_RECIPIENT, 50000),)
        senders = tuple("tb1q" + format(i, "038d") for i in range(300)) + (B_PAYER,)
        c, tid = locked()
        self.assertEqual(outcome(c, tid, btc_tx(outs=outs, frm=senders), CUTOFF), "COMPLETED")

    def test_a_dead_page_does_not_block_a_leg_already_proven_on_time(self):
        c = make_contract()
        tid = open_trade(c)
        lock_with(c, tid, [evm_url(), evm_url(TXA2), btc_url()])
        pages = {evm_url(): evm_tx(at=HOUR), evm_url(TXA2): HttpError(500), btc_url(): btc_tx(at=2 * HOUR)}
        self.assertEqual(json.loads(resolve(c, tid, pages, 2 * HOUR + 60))["tier1_outcome"], "COMPLETED")

    def test_two_hosts_must_show_the_same_transaction(self):
        leg = m._validate_leg(json.dumps(leg_a(explorers=[EVM_HOST, ALT])), None, "a")
        def pages(second):
            with FakeWeb({evm_url(): evm_tx(at=HOUR), evm_url(host=ALT): second}):
                return m._gather_pages([evm_url(), evm_url(host=ALT)], {"a": leg, "b": leg})
        self.assertEqual(m._leg_eval(pages(evm_tx(at=HOUR)), leg, iso(0), 0, set(), 2)["status"], "on_time")
        self.assertEqual(m._leg_eval(pages(HttpError(404)), leg, iso(0), 0, set(), 2)["status"], "none")


class PayableCallsAlwaysRefund(unittest.TestCase):
    def test_a_deadline_that_overflows(self):
        c = make_contract()
        set_caller(PARTY_A)
        r = result_of(call_payable(c, "create_trade", 1000, PARTY_B, "t",
                                   json.dumps(leg_a(deadline="9999-12-31T23:59:59-14:00")), json.dumps(leg_b()), 0, 0, 1))
        self.assertEqual((r["ok"], r["refunded"]), (False, "1000"))

    def test_look_alike_with_another_chain_label(self):
        c = make_contract()
        open_trade(c)
        set_now(0)
        set_caller(STRANGER)
        r = result_of(call_payable(c, "create_trade", 1000, JURORS[0], "t",
                                   json.dumps(leg_a(chain="base-other")), json.dumps(leg_b(recipient="tb1q" + "z" * 38)), 0, 0, 1))
        self.assertFalse(r["ok"])


if __name__ == "__main__":
    unittest.main()
