"""Integration check of the nsupdate backend against the dev BIND (see dev/bind).

Not collected by pytest. Run:  python -m tests.integration_bind <host> <port>
"""
import re
import sys
from pathlib import Path

from app.dns import BackendError, ListingUnavailable, RRSet
from app.dns.nsupdate import NSUpdateBackend

host, port = sys.argv[1], int(sys.argv[2])
conf = (Path(__file__).parents[2] / "dev/bind/named.conf").read_text()
secret = re.search(r'secret "([^"]+)"', conf).group(1)
cfg = {"server": host, "port": port, "key_name": "dns-manager-dev"}


def expect_error(fn, text):
    try:
        fn()
    except BackendError as e:
        assert text in str(e), e
        return
    raise AssertionError("expected BackendError")


b = NSUpdateBackend("dev.test", cfg, {"key_secret": secret})
b.check()
names = {(r.name, r.rtype) for r in b.list_records()}
assert {("www", "A"), ("@", "MX"), ("@", "TXT"), ("@", "NS")} <= names, names
assert ("@", "SOA") not in names

for rr in [RRSet("it", "A", 120, ["192.0.2.1", "192.0.2.2"]), RRSet("it", "TXT", 60, ["x" * 600 + ' "q"']),
           RRSet("_sip._tcp.it", "SRV", 60, ["10 5 5060 sip.dev.test."]), RRSet("*.wild", "AAAA", 60, ["2001:db8::1"])]:
    if b.get_rrset(rr.name, rr.rtype):
        b.apply("delete", rr)
    b.apply("create", rr)
    got = b.get_rrset(rr.name, rr.rtype)
    assert got and got.values == sorted(rr.values) and got.ttl == rr.ttl, got
    expect_error(lambda: b.apply("create", rr), "already exists")

a = RRSet("it", "A", 300, ["192.0.2.9"])
b.apply("update", a)
assert b.get_rrset("it", "A").values == ["192.0.2.9"]
assert any(r.name == "it" and r.rtype == "A" and r.ttl == 300 for r in b.list_records())
b.apply("delete", a)
assert b.get_rrset("it", "A") is None
expect_error(lambda: b.apply("delete", a), "does not exist")
expect_error(lambda: b.apply("update", a), "does not exist")
b.apply("upsert", a)
b.apply("upsert", a)
b.apply("delete", a)

bad = NSUpdateBackend("dev.test", cfg, {"key_secret": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="})
expect_error(bad.check, "TSIG")
expect_error(lambda: bad.apply("upsert", a), "TSIG")
expect_error(NSUpdateBackend("other.test", cfg, {"key_secret": secret}).check, "")

n = NSUpdateBackend("noaxfr.test", cfg, {"key_secret": secret})
n.check()
try:
    n.list_records()
    raise AssertionError("AXFR should be refused")
except ListingUnavailable as e:
    print("noaxfr:", e)
n.apply("upsert", RRSet("it", "A", 60, ["192.0.2.3"]))
print("OK")
