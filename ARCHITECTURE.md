# TwinLeg - Architecture

TwinLeg is a dispute protocol for a two-leg cross-chain OTC swap: party A sends asset X on chain 1, party B sends asset Y on chain 2. It is a single GenLayer Intelligent Contract (`contract.py`).

## 1. What it keeps from TradeAnchor, and what is new

Kept, because it shipped and was accepted: a two-tier outcome (automatic Tier 1, staked jury Tier 2), frozen evidence committed by a root hash, a commit-reveal jury drawn from a drand round that did not exist at appeal time (integer-only, replayable with `verify_jury_selection`), a pull-payment credit ledger (`pending_withdrawals` plus `withdraw()`), and validators that re-derive the decision and must match exactly in code (`gl.vm.run_nondet_unsafe`, no LLM comparator).

New, and the reason this is not a reskin:

| Topic | TradeAnchor | TwinLeg |
|---|---|---|
| Anchor | one address and one amount | two legs, each with chain, recipient, optional payer, token contract, exact base-unit amount, its own deadline and its own explorers |
| Proof | text proximity or one Blockscout record | structured record per leg, family-specific (Blockscout v2 for EVM chains, mempool.space for Bitcoin), proven in code |
| Who decides "paid" | code plus an LLM outcome | code only. A model writes a short note that is stored but never decides |
| Outcomes | 4 | 7, derived by a fixed table (section 3) |
| Lateness | none | a grace window and a penalty recorded at creation |
| Payments | one transaction proves one trade | one transaction proves one leg of one trade |
| Jury | may vote any outcome | may vote only outcomes the frozen evidence supports (the admissible set) |
| Payable errors | revert | refund to the caller's ledger and return `{ok: false}` |

## 2. Anchoring both legs

`create_trade(party_b, trade_terms, leg_a_json, leg_b_json, late_grace_seconds, late_penalty_bps, min_evidence_hosts)` with the stake attached. Leg A is A's payment, leg B is B's payment. Each leg is a strict JSON object (unknown fields are rejected):

| Field | Rule |
|---|---|
| `kind` | `evm` or `btc` |
| `chain` | label, 2-32 characters; the two legs must differ |
| `recipient` | address of that family |
| `payer` | optional address; when set, only a transfer from it counts |
| `token` | empty for the native coin, else a 0x contract address (evm only) |
| `amount` | whole base units (wei, token units, satoshi), greater than zero |
| `decimals` | 18 for native EVM, 8 for Bitcoin, recorded for tokens and checked against the record |
| `symbol` | display label |
| `deadline` | ISO time, between 1 hour and 30 days from now, one per leg |
| `explorers` | 1-3 entries, `host` or `mempool.space/signet`; exact host match only |

One open swap per recipient: two live trades may not anchor a payment to the same recipient in the same asset (neither the amount nor the free-text chain label matters). A trade holds its two anchors until it is finalized or cancelled, or, while unaccepted, until its first leg deadline. Without this rule a third party could open a look-alike trade on someone else's recipient, resolve it first with the real payment, claim that payment, and leave the real trade looking unpaid. A conflicting `create_trade` is refunded with an error asking for a fresh receiving address.

Explorer rules: no two entries of one leg may share a registrable domain; the two legs may not share an explorer; an evidence URL must be https, have no credentials, port, query or fragment, use the exact transaction API path of the leg's family with a lowercase id, and (Bitcoin) carry the network prefix recorded for that explorer. Two URLs for the same transaction on one explorer, or a repeated URL, reject the submission. `min_evidence_hosts` counts distinct hosts, not URLs. With 2, each leg must list two explorers, each submission must cover two, and a leg is proven only when both show the same transaction.

## 3. Proof, statuses and the outcome table

For one leg, `_leg_eval` reads the frozen records and returns a status:

- `on_time`: a successful, confirmed transaction made between trade creation and the leg deadline, paying the recipient (from the payer when one is recorded) in the recorded asset, with an amount equal to the recorded amount, using integer arithmetic. Outputs to the recipient inside one transaction are summed.
- `late`: the same, made after the deadline but inside the grace window.
- `none`: neither.

A record is ignored when its transaction was already claimed by another trade or leg (`payment_claims`), when it comes from an explorer that is not on that leg's list, or when its own hash differs from the id in its URL.

Outcome table (`_derive`), with A's status first:

| A | B | Outcome | Settlement |
|---|---|---|---|
| on_time | on_time | COMPLETED | each stake back |
| late | on_time | PARTIAL_A_LATE | A pays `stake * late_penalty_bps / 10000` to B |
| on_time | late | PARTIAL_B_LATE | B pays that penalty to A |
| late | late | PARTIAL_BOTH_LATE | penalties cancel, each stake back |
| proven | none | BREACHED_B | A takes both stakes |
| none | proven | BREACHED_A | B takes both stakes |
| none | none | UNDETERMINED | each stake back |

Lateness never creates a breach by itself; an unpaid leg does, but only once it is final.

No proof window is ever shortened. Each party may file and add links until `evidence_deadline` (3 days after the last leg cutoff), whatever the other party does. When both have submitted, the trade can be resolved early only if both legs are proven on time. Every other outcome (late, breach, undetermined) waits for `evidence_deadline`, because until then a party may still add the link that proves its payment. An appeal can only widen a leg that was not proven; it never makes a proven leg unproven.

Finality (the no-early-escape rule): a leg is final when it is proven, or when its deadline plus `late_grace_seconds` has passed. `resolve_tier1` records an outcome only when both legs are final. Until then the call reverts and the trade stays `evidence_locked`, so a party that has not had its full time cannot be declared in breach, and a party cannot void the trade early to recover its stake.

## 4. Consensus

Inside the non-deterministic block each validator fetches every locked URL, freezes it and evaluates both legs with no claims. Everything is caught inside the block and returned as values. Validators must agree exactly on: the fetch-failure flag, the status of both legs (with the proving transaction keys), and the evidence manifest `[url, excerpt_sha256, tx facts, failed]` of every page. They also check that the leader's stored pages are exactly the pages its manifest describes. The model's short note is the only field allowed to differ.

A page is frozen as its canonical parsed facts (success, time, and only the transfers to a leg's recipient), not the raw JSON. Volatile fields such as a confirmation counter cannot break consensus, and a link to a huge unrelated transaction cannot exceed the size validators accept. Only what every validator reproduced is stored and covered by the evidence root.

Each page ends in one of three states:

- record: the transaction named by the URL.
- absent: the explorer explicitly answers not found (HTTP 404 or 422, or its not-found message). The leg stays unproven. No breach is ruled before the evidence window ends, so explorer lag right after a deadline cannot hurt a party that paid.
- failed: anything else (timeout, server error, rate limit, a page that is not the record). Validators then ask the same explorer for a transaction that cannot exist. If it answers not found, the explorer works and the page is a dead link; otherwise the explorer is down.

An explorer that is down never leads to a ruling against the leg that needs it: `resolve_tier1` reverts and can be retried, and `expire_unresolved` returns both stakes 14 days after the evidence window. A dead link on a working explorer blocks for at most 7 days after the window; after that `resolve_tier1` rules without it, because otherwise a party that never paid could void its breach with a link that never loads.

After consensus the contract applies the ledger (claims are contract state, so every validator sees the same ones) and the finality rule, then stores the frozen evidence and its root.

## 5. Tier 2: a jury that can only choose what the evidence supports

`_admissible(ea, eb)` is the strict outcome plus every outcome reachable by accepting a near-miss for a leg that was not proven: a wrong amount inside the window counts as `on_time`, a wrong amount inside the grace window or an exact amount after it counts as `late`. A leg with no matching record never widens, and neither does a payment below 99% of the agreed amount.

- `appeal` is refused (and refunded) when the admissible set is only the strict outcome: the frozen evidence leaves nothing to decide.
- Jurors can reveal only outcomes in the admissible set.
- A majority for the strict outcome needs no further check. A majority for any other outcome needs the frozen evidence to re-hash to its root, the outcome to be admissible, and a validator-run reading of the trade terms (`_lenient_check`, which is given the agreed and the paid amount, the deadline and the payment time) whose boolean answer must match exactly. On failure Tier 1 stands, nobody is slashed for disagreeing, and the bond is returned.
- On success the near-miss transactions are claimed so no other trade can reuse them.

Jury mechanics are carried over from TradeAnchor: pool snapshot at acceptance, holds so nobody can unstake to dodge a case, parties excluded, stake-weighted integer draw from the drand round fixed at appeal time, commit hash bound to juror and case, slashing for wrong votes and non-reveals, forfeited bond paid to the verified majority.

## 6. Money and recovery

Every payout only credits `pending_withdrawals`; `withdraw()` zeroes the ledger before it transfers. `get_accounting()` recomputes escrow, appeal bonds, juror stakes and pending balances from stored state and compares the sum with the contract balance.

Payable calls (`create_trade`, `accept_trade`, `appeal`, `register_juror`) validate before changing state. An invalid call credits the attached value to the caller's ledger and returns `{"ok": false, "error", "refunded"}` instead of reverting, because some runtimes keep the value of a reverted payable call.

| Stuck state | Exit |
|---|---|
| created | `cancel_trade` (party A) |
| open, no evidence locked | `expire_unevidenced` (locks if it can, else UNDETERMINED) |
| evidence_locked, Tier 1 never agrees | `resolve_tier1` ignores dead links after 7 days, `expire_unresolved` after 14 days |
| tier1_resolved | `finalize_unappealed` after the appeal window |
| appeal_filed or appealed, cannot finalize | `expire_stuck_appeal` after 7 days |
| appealed, reveals done | `finalize_jury` |

All of them are permissionless except `cancel_trade`.

## 7. Time

Every deadline check goes through `_now_utc()`, which reads `gl.message_raw["datetime"]`, the transaction timestamp that is identical for every validator. It measures transaction time, not real-world time. Explorer record times come from the explorer; for Bitcoin that is the block time.

## 8. Known limitations

- The contract cannot know who controls an address. Party B must check that leg A's recipient is an address B controls, and party A the same for leg B. The app asks for this confirmation at acceptance.
- A recipient that is a contract which rejects payments cannot be paid, and its payer would be in breach. Bitcoin addresses are checked (checksum and network), but the contract cannot tell what an EVM address does; accept only ordinary wallets.
- An appeal whose jury nobody draws ends after the timeout with the bond returned. Anyone can call `draw_jury`, so the other party can prevent that delay.
- One live swap per recipient and asset, across all chains. A market maker reusing one deposit address must finish one swap before opening the next, or use a new address. Someone who opens a swap on a recipient first can block that recipient for others until their swap ends; the blocked party is refunded and can use another address.
- Party B must accept at least 30 minutes before party A's deadline, so it cannot accept in the last second and leave party A no time to pay. Party A is not notified by the contract; for a Bitcoin leg A choose a much longer deadline, since a block can take longer than 30 minutes.
- A leg must be paid in one transaction. Partial payments are not added together: two halves each fall under the 99% floor, so the leg counts as unpaid and there is nothing to appeal.
- An accepted near-miss settles like a full payment. The shortfall (up to 1% of the amount) is not compensated; the parties' terms, the jury and the model reading are the only guard.
- One transaction proves one leg. A batch payment that covers two trades in one transaction proves only the first one resolved; pay each leg in its own transaction.
- If an explorer stays down for 14 days after the evidence window, a leg that depends on it cannot be ruled and both stakes go back, even if one party never paid. Accept only explorers you trust to stay up.
- A breach is ruled at the earliest 3 days after the last cutoff, because the evidence window is never cut short.
- Blockscout shows a limited number of token transfers in a transaction record; a token payment inside a very large batch may not be visible.
- `payer` is optional. Without it, any sender paying the recipient the exact amount inside the window proves the leg.
- Only native-coin and token transfers visible in the explorer record count. A payment forwarded by a contract as an internal transfer is not seen.
- Bitcoin time is the block time, which miners set loosely (it can differ from wall-clock time by up to about two hours). Give Bitcoin legs a grace window. One confirmation is required; deeper confirmation depth is not checked.
- The Blockscout token-transfer shape (`token_transfers[]` inside the transaction record) is parsed as documented; the native-coin path was verified live in TradeAnchor. The first live test of a token leg should be a small one.
- Explorers are trusted for what they show. Exact-host matching stops look-alike hosts, not a wrong answer from a listed explorer.
- The jury is stake-weighted, not a full Sybil defence. Randomness is a public drand round fetched through the validators' web access, not an on-chain VRF.
- The lenient reading of the terms is a model judgment. It can only move an outcome toward one the code already found admissible.
- `get_stats` and `get_accounting` scan all trades; they are meant for demo-scale deployments.
- The Studio runtime may keep the value of a payable call that reverts for reasons outside the contract (for example an invalid method name). Contract-level validation failures are refunded.
