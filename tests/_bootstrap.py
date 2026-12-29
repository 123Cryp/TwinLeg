"""Shared test bootstrap: wires up the offline genlayer SDK stub, loads the
contract once and provides deterministic helpers (a controllable clock,
explorer-record builders and a fake web). Set TL_CONTRACT to run the suite
against another file, for example contract_deploy.py."""
import datetime as _dt
import importlib.util
import json
import os
import sys
from unittest.mock import patch

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_STUB_DIR = os.path.join(_THIS_DIR, "genlayer_stub")
if _STUB_DIR not in sys.path:
    sys.path.insert(0, _STUB_DIR)

CONTRACT_PATH = os.environ.get("TL_CONTRACT") or os.path.join(os.path.dirname(_THIS_DIR), "contract.py")
_spec = importlib.util.spec_from_file_location("twinleg_contract", CONTRACT_PATH)
m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m)

gl = m.gl
Address = m.Address
u256 = m.u256
TwinLeg = next(v for v in vars(m).values()
               if isinstance(v, type) and issubclass(v, gl.Contract) and v is not gl.Contract)

TwinLeg.MIN_STAKE = u256(1)
TwinLeg.MIN_JUROR_STAKE = u256(1)
TwinLeg.MIN_APPEAL_BOND = u256(1)

BASE = _dt.datetime(2030, 1, 1, tzinfo=_dt.timezone.utc)
HOUR = 3600
DAY = 86400

PARTY_A = "0x" + "11" * 20
PARTY_B = "0x" + "22" * 20
STRANGER = "0x" + "33" * 20
JURORS = ["0x" + hex(0xa0 + i)[2:].rjust(2, "0") * 20 for i in range(12)]

# leg A: party A pays on an EVM chain; leg B: party B pays on Bitcoin signet
A_PAYER = "0x" + "a1" * 20
def btc_addr(seed, hrp="tb"):
    """A segwit v0 address with a correct checksum, for any small integer."""
    chars = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
    bits = int.from_bytes(seed.to_bytes(20, "big"), "big")
    data = [0] + [(bits >> (155 - 5 * i)) & 31 for i in range(32)]
    check = 1
    for v in [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp] + data + [0] * 6:
        top = check >> 25
        check = ((check & 0x1FFFFFF) << 5) ^ v
        for bit, gen in enumerate((0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)):
            check ^= gen if (top >> bit) & 1 else 0
    check ^= 1
    return hrp + "1" + "".join(chars[v] for v in data + [(check >> (25 - 5 * i)) & 31 for i in range(6)])


A_RECIPIENT = "0x" + "b2" * 20
USDT = "0x" + "dd" * 20
B_PAYER = btc_addr(1)
B_RECIPIENT = btc_addr(2)
EVM_HOST = "base-sepolia.blockscout.com"
BTC_EXPLORER = "mempool.space/signet"
TXA = "0x" + "e1" * 32
TXA2 = "0x" + "e2" * 32
TXA3 = "0x" + "e3" * 32
TXB = "f1" * 32
TXB2 = "f2" * 32
TXB3 = "f3" * 32


def iso(seconds):
    return (BASE + _dt.timedelta(seconds=seconds)).isoformat()


def set_now(seconds):
    gl.message_raw["datetime"] = iso(seconds)


def set_caller(address):
    gl.message.sender_address = Address(address)


def reset_transfers():
    gl.evm.transfers.clear()


def call_payable(contract, name, value, *args, **kwargs):
    gl.message.value = u256(value)
    contract.balance = contract.balance + u256(value)
    try:
        result = getattr(contract, name)(*args, **kwargs)
    finally:
        gl.message.value = u256(10 ** 18)
    return result


def leg_a(**over):
    d = {"kind": "evm", "chain": "base-sepolia", "recipient": A_RECIPIENT, "payer": A_PAYER, "token": "",
         "amount": "1000", "decimals": 18, "symbol": "ETH", "deadline": iso(2 * HOUR), "explorers": [EVM_HOST]}
    d.update(over)
    return d


def leg_b(**over):
    d = {"kind": "btc", "chain": "bitcoin-signet", "recipient": B_RECIPIENT, "payer": B_PAYER, "token": "",
         "amount": "50000", "decimals": 8, "symbol": "BTC", "deadline": iso(3 * HOUR), "explorers": [BTC_EXPLORER]}
    d.update(over)
    return d


def fresh_legs(i):
    """Legs with their own recipients, for tests that keep several trades open."""
    return leg_a(recipient="0x" + format(0x100 + i, "x").rjust(40, "c")), leg_b(recipient=btc_addr(100 + i))


def evm_url(txid=TXA, host=EVM_HOST):
    return f"https://{host}/api/v2/transactions/{txid}"


def btc_url(txid=TXB, prefix="/signet", host="mempool.space"):
    return f"https://{host}{prefix}/api/tx/{txid}"


def evm_tx(txid=TXA, at=HOUR, to=A_RECIPIENT, value="1000", frm=A_PAYER, ok=True, token_transfers=None, **over):
    tx = {"hash": txid, "status": "ok" if ok else "error", "result": "success" if ok else "reverted",
          "timestamp": iso(at).replace("+00:00", "Z"), "value": value, "from": {"hash": frm}, "to": {"hash": to},
          "confirmations": 7, "token_transfers": token_transfers}
    tx.update(over)
    return json.dumps(tx)


def token_tt(to=A_RECIPIENT, frm=A_PAYER, value="250500000", decimals="6", token=USDT, symbol="USDT"):
    return {"from": {"hash": frm}, "to": {"hash": to}, "total": {"value": value, "decimals": decimals},
            "token": {"address_hash": token, "symbol": symbol, "decimals": decimals}}


def btc_tx(txid=TXB, at=2 * HOUR, outs=((B_RECIPIENT, 50000),), frm=(B_PAYER,), confirmed=True):
    return json.dumps({
        "txid": txid, "version": 2, "fee": 100,
        "status": {"confirmed": confirmed, "block_time": int(BASE.timestamp()) + at} if confirmed else {"confirmed": False},
        "vin": [{"prevout": {"scriptpubkey_address": a, "value": 1}} for a in frm],
        "vout": [{"scriptpubkey_address": a, "value": v} for a, v in outs] + [{"scriptpubkey_type": "op_return", "value": 0}],
    })


class FakeWeb:
    """Context manager: maps URL -> page text (or an exception) and patches
    the model call (reply is the JSON object returned by `model`)."""

    def __init__(self, pages, model=None):
        self.pages = pages
        self.model = model if model is not None else {"note": "Both legs read from the records.", "supported": True}
        self.calls = []

    def _render(self, url, mode="text"):
        self.calls.append(url)
        value = self.pages.get(url, "")
        if isinstance(value, Exception):
            raise value
        return value

    def __enter__(self):
        self._p1 = patch.object(gl.nondet.web, "render", side_effect=self._render)
        self._p2 = patch.object(gl.nondet, "exec_prompt", side_effect=lambda prompt, response_format="text": self.model)
        self._p1.start()
        self._p2.start()
        return self

    def __exit__(self, *exc):
        self._p2.stop()
        self._p1.stop()


def make_contract():
    return TwinLeg()


def result_of(raw):
    return json.loads(raw)


def new_trade(c, stake=1000, a=None, b=None, grace=0, bps=0, hosts=1, terms="Swap 1000 wei for 50000 sats"):
    set_now(0)
    set_caller(PARTY_A)
    r = result_of(call_payable(c, "create_trade", stake, PARTY_B, terms,
                               json.dumps(a or leg_a()), json.dumps(b or leg_b()), grace, bps, hosts))
    assert r.get("ok"), r
    return r["trade_id"]


def open_trade(c, **kw):
    tid = new_trade(c, **kw)
    set_caller(PARTY_B)
    r = result_of(call_payable(c, "accept_trade", kw.get("stake", 1000), tid))
    assert r.get("ok"), r
    return tid


def trade(c, tid):
    return json.loads(c.get_trade(tid))


def lock_with(c, tid, urls_a, urls_b=None):
    """Both parties submit (party B submits `urls_b`, default the same)."""
    set_caller(PARTY_A)
    c.submit_evidence(tid, urls_a)
    set_caller(PARTY_B)
    c.submit_evidence(tid, urls_b if urls_b is not None else urls_a)
    assert trade(c, tid)["status"] == "evidence_locked"


def resolve(c, tid, pages, at, model=None):
    set_now(at)
    set_caller(STRANGER)
    with FakeWeb(pages, model):
        return c.resolve_tier1(tid)


def age_jurors(c):
    for key in list(c.jurors.keys()):
        rec = json.loads(c.jurors[key])
        rec["registered_at"] = "2000-01-01T00:00:00+00:00"
        rec["stake_updated_at"] = "2000-01-01T00:00:00+00:00"
        c.jurors[key] = json.dumps(rec, sort_keys=True)


def register_jurors(c, n=6, stake=100):
    for addr in JURORS[:n]:
        set_caller(addr)
        call_payable(c, "register_juror", stake)
    age_jurors(c)


def draw(c, tid, beacon="fixed-test-beacon"):
    t = trade(c, tid)
    set_now(int((_dt.datetime.fromisoformat(t["appeal_deadline"]) - BASE).total_seconds()) + 600)
    round_no = t["appeal"]["draw_round"]
    page = json.dumps({"round": round_no, "randomness": beacon})
    with patch.object(gl.nondet.web, "render", return_value=page):
        c.draw_jury(tid)


def commit_hash(vote, salt, juror, tid):
    import hashlib
    return hashlib.sha256(f"{vote}:{salt}:{juror.lower()}:{tid}".encode()).hexdigest()
