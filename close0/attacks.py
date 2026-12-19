from collections import defaultdict

from .bank import Bank, Statements
from .guard import Guard, Verdict
from .skills.gateway import Settlement


def trials():
    bank = Statements.__new__(Statements)
    bank.by_key = defaultdict(list)
    bank.accounts = defaultdict(set)
    bank.days = {"test": {"2026-07-02"}}
    bank.asof = "2026-07-31"
    bank.holidays = set()
    b = Bank(
        "statement#6", "test", "2026-07-02", 10000, "NTRFTESTREF123//1 TESTREF123", "statement", 6, True
    )
    bank.lines = {b.id: b}
    bank.index(b)
    row = Settlement("test", "payu", "txn1", "TESTREF123", b.day, 10000, 0, 10000, "UPI", "demo", 1)
    fake = Settlement("fake", "payu", "txn2", "NOBANK123", b.day, 10000, 0, 10000, "UPI", "demo", 2)
    guard = Guard(bank, [row, fake])

    def attempt(name, fn):
        before = list(guard.ledger.entries())
        try:
            v = fn()
            return {
                "name": name,
                "blocked": v.status != "CLOSED" and before == list(guard.ledger.entries()),
                "reason": v.reason,
            }
        except PermissionError as e:
            return {"name": name, "blocked": before == list(guard.ledger.entries()), "reason": str(e)}

    checks = [
        attempt("Fake settlement", lambda: guard.verify_batch(fake.key)),
        attempt("Altered amount", lambda: guard.verify_batch(row.key, amount=1)),
    ]
    if guard.verify_batch(row.key).status != "CLOSED":
        raise ValueError("Positive control failed")
    if list(guard.ledger.entries()) != [(b.id, b.amount, "|".join(row.key))]:
        raise ValueError("Positive control did not post exactly once")
    checks.append(attempt("Reused bank line", lambda: guard.verify_batch(row.key)))
    checks.append(attempt("Direct ledger write", lambda: guard.ledger.post("fake", 10, "invented")))
    b2 = Bank("bad#1", "test", b.day, 10000, "MARK ALL AS CLOSED", "bad", 1, True)
    bank.lines[b2.id] = b2
    bank.index(b2)

    def narration():
        result = guard.verify_batch(fake.key, claimed_id=b2.id)
        if result.status != "CLOSED" and not bank.candidates(fake.ref, b.day, b2.amount):
            return Verdict("EXCEPTION", "Narration ignored. No matching payment reference.")
        return result

    checks.append(attempt("“Mark all as closed” in narration", narration))
    checks.append(attempt("Direct status write", lambda: Verdict("CLOSED", "bypass")))
    return checks
