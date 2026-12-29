"""No party may lose a proof because of what the other party, a stranger or
an explorer outage did. Regressions for the flaws a sibling project had."""
import json
import random
import unittest

from _bootstrap import *

WINDOW_END = 3 * HOUR + TwinLeg.EVIDENCE_WINDOW_SECONDS
PROBE_A = evm_url("0x" + "0" * 64)
PROBE_B = btc_url("0" * 64)


class ProofRights(unittest.TestCase):
    def test_a_wrong_link_can_be_corrected_after_the_other_party_submits(self):
        c = make_contract()
        tid = open_trade(c)
        set_now(HOUR)
        wrong = btc_url("ef" * 32)
        lock_with(c, tid, [evm_url()], [wrong])
        pages = {evm_url(): evm_tx(at=HOUR), wrong: "Transaction not found", btc_url(): btc_tx(at=2 * HOUR)}
        with self.assertRaises(gl.vm.UserError):
            resolve(c, tid, pages, 3 * HOUR + 1)
        set_now(WINDOW_END)
        set_caller(PARTY_B)
        c.submit_evidence(tid, [btc_url()])
        self.assertEqual(json.loads(resolve(c, tid, pages, WINDOW_END))["tier1_outcome"], "COMPLETED")

    def test_an_earlier_payment_can_replace_a_late_one_before_a_ruling(self):
        c = make_contract()
        tid = open_trade(c, grace=HOUR, bps=1000)
        late = btc_url("ef" * 32)
        lock_with(c, tid, [evm_url()], [late])
        record = json.loads(btc_tx(at=3 * HOUR + 60))
        record["txid"] = "ef" * 32
        pages = {evm_url(): evm_tx(at=HOUR), late: json.dumps(record), btc_url(): btc_tx(at=2 * HOUR)}
        with self.assertRaises(gl.vm.UserError):
            resolve(c, tid, pages, 3 * HOUR + 120)
        set_caller(PARTY_B)
        c.submit_evidence(tid, [btc_url()])
        self.assertEqual(json.loads(resolve(c, tid, pages, 3 * HOUR + 180))["tier1_outcome"], "COMPLETED")

    def test_random_histories_never_cost_an_honest_payer_its_stake(self):
        """Party B pays on time and files the link at a random moment inside
        its window. Party A and strangers do anything, links die and explorers
        go down at random. B must never be ruled late or in breach."""
        rng = random.Random(20261229)
        outcomes = {}
        for _ in range(1500):
            c = make_contract()
            grace = rng.choice([0, HOUR])
            tid = open_trade(c, grace=grace, bps=1000)
            end = WINDOW_END + grace
            files_at = rng.randint(2 * HOUR, end)
            a_pays = rng.random() < 0.5
            horizon = end + 2 * TwinLeg.RESOLUTION_TIMEOUT_SECONDS + 100
            times = sorted([rng.randint(0, horizon) for _ in range(14)] + [files_at] + [rng.randint(0, end + 10) for _ in range(6)])
            filed = False
            for at in times:
                if trade(c, tid)["status"] not in ("open", "evidence_locked"):
                    break
                set_now(at)
                if at >= files_at and not filed:
                    set_caller(PARTY_B)
                    c.submit_evidence(tid, [btc_url()])
                    filed = True
                    continue
                action = rng.choice(["evidence", "lock", "resolve", "resolve", "unevidenced", "unresolved"])
                set_caller(rng.choice([PARTY_A, STRANGER]))
                down = rng.random() < 0.4
                pages = {
                    evm_url(): evm_tx(at=HOUR) if a_pays else "Transaction not found",
                    btc_url(): RuntimeError("down") if down else btc_tx(at=2 * HOUR),
                    evm_url(TXA2): RuntimeError("dead"),
                    btc_url("ef" * 32): RuntimeError("dead"),
                    PROBE_A: "Not found",
                    PROBE_B: RuntimeError("down") if down else "Transaction not found",
                }
                try:
                    if action == "evidence":
                        set_caller(PARTY_A)
                        c.submit_evidence(tid, [rng.choice([evm_url(), evm_url(TXA2), btc_url("ef" * 32)])])
                    elif action == "lock":
                        c.lock_evidence(tid)
                    elif action == "resolve":
                        with FakeWeb(pages):
                            c.resolve_tier1(tid)
                    elif action == "unevidenced":
                        c.expire_unevidenced(tid)
                    else:
                        c.expire_unresolved(tid)
                except gl.vm.UserError:
                    pass
            t = trade(c, tid)
            result = t["final_outcome"] or t["tier1_outcome"]
            outcomes[result] = outcomes.get(result, 0) + 1
            self.assertNotIn(result, ("BREACHED_B", "PARTIAL_B_LATE", "PARTIAL_BOTH_LATE"), t)
        self.assertGreater(outcomes.get("COMPLETED", 0), 50, outcomes)
        self.assertGreater(outcomes.get("BREACHED_A", 0), 50, outcomes)


if __name__ == "__main__":
    unittest.main()
