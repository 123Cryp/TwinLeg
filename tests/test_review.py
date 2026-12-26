"""Regressions from the internal review of 26 December 2026."""
import json
import unittest

from _bootstrap import *
from test_jury import NEAR_PAGES, URLS, JuryBase


class DustPayment(JuryBase):
    PAGES = {evm_url(): evm_tx(at=HOUR), btc_url(): btc_tx(at=2 * HOUR, outs=((B_RECIPIENT, 1),))}

    def test_dust_cannot_reach_a_jury(self):
        self.assertEqual(self.t["tier1_outcome"], "BREACHED_B")
        r = self.appeal()
        self.assertFalse(r["ok"])
        self.assertIn("Nothing to appeal", r["error"])


class NearMissFacts(JuryBase):
    def test_the_model_is_told_what_was_paid(self):
        self.appeal_and_draw()
        self.vote_all({a: "COMPLETED" for a in self.selected()})
        prompts = []
        t = trade(self.c, self.tid)
        import datetime as dt
        end = dt.datetime.fromisoformat(t["jury"]["reveal_deadline"])
        set_now(int((end - BASE).total_seconds()) + 10)
        original = gl.nondet.exec_prompt
        gl.nondet.exec_prompt = lambda prompt, response_format="text": prompts.append(prompt) or {"supported": True}
        try:
            self.c.finalize_jury(self.tid)
        finally:
            gl.nondet.exec_prompt = original
        facts = json.loads(prompts[0].split("FACTS: ")[1].split("\nOUTCOME")[0])
        self.assertEqual((facts["b"]["agreed_amount"], facts["b"]["paid_amount"]), ("50000", "49999"))
        self.assertTrue(facts["b"]["paid_at"] and facts["b"]["deadline"])

    def test_the_floor_is_exact(self):
        for sats, lenient in ((49499, []), (49500, ["on_time"]), (60000, ["on_time"])):
            page = {"url": btc_url(), "tx": m._parse_record(btc_tx(at=HOUR, outs=((B_RECIPIENT, sats),)))}
            leg = m._validate_leg(json.dumps(leg_b()), BASE, "leg_b")
            self.assertEqual(m._leg_eval([page], leg, iso(0), 0, set())["lenient"], lenient, sats)


class SplitPayment(unittest.TestCase):
    def test_two_halves_are_not_added_together(self):
        other = "cd" * 32
        pages = []
        for txid in (TXB, other):
            record = json.loads(btc_tx(at=HOUR, outs=((B_RECIPIENT, 25000),)))
            record["txid"] = txid
            pages.append({"url": btc_url(txid), "tx": m._parse_record(json.dumps(record))})
        leg = m._validate_leg(json.dumps(leg_b()), BASE, "leg_b")
        r = m._leg_eval(pages, leg, iso(0), 0, set())
        self.assertEqual((r["status"], r["lenient"], r["seen"]), ("none", [], 2))


class LastSecondAcceptance(unittest.TestCase):
    def accept(self, at):
        c = make_contract()
        tid = new_trade(c)
        set_now(at)
        set_caller(PARTY_B)
        return c, result_of(call_payable(c, "accept_trade", 1000, tid))

    def test_party_a_keeps_time_to_pay(self):
        lead = TwinLeg.ACCEPT_LEAD_SECONDS
        c, late = self.accept(2 * HOUR - lead + 1)
        self.assertFalse(late["ok"])
        self.assertIn("enough time", late["error"])
        self.assertEqual(int(c.get_pending_withdrawal(PARTY_B)), 1000)
        self.assertTrue(self.accept(2 * HOUR - lead)[1]["ok"])


if __name__ == "__main__":
    unittest.main()
