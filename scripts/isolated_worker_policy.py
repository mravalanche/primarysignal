"""Fixed egress rules for the two disposable worker namespaces."""

import inspect
import ipaddress
import json
from dataclasses import dataclass
from typing import Any, cast

from primary_signal.retrieval.fixture_rpc import FIXTURE_RPC_HOST, FIXTURE_RPC_PORT
from scripts.publication_smoke_fixture import FixtureBoundaryError, require

WORKER_POLICY_TABLE = "synthetic_worker"
WORKER_RPC_INTERFACE = "rpc0"
WORKER_DB_INTERFACE = "db0"
_DATABASE_HOST = "198.51.100.10"
_DATABASE_PORT = 5432
_WORKERS = {"feed_processor": "11", "article_processor": "12"}
_CHAINS = ("input", "output", "forward")
_RFC1918 = tuple(
    ipaddress.IPv4Network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


@dataclass(frozen=True, kw_only=True)
class WorkerPolicyEndpoints:
    """Exact RFC1918 endpoints for the managed disposable fixture."""

    rpc_worker: str
    rpc_peer: str
    db_worker: str
    db_peer: str

    def __post_init__(self) -> None:
        addresses = (self.rpc_worker, self.rpc_peer, self.db_worker, self.db_peer)
        for raw in addresses:
            if type(raw) is not str:
                raise ValueError("managed worker endpoints must use canonical RFC1918 IPv4")
            try:
                address = ipaddress.IPv4Address(raw)
            except ValueError:
                raise ValueError(
                    "managed worker endpoints must use canonical RFC1918 IPv4"
                ) from None
            if str(address) != raw or not any(address in block for block in _RFC1918):
                raise ValueError("managed worker endpoints must use canonical RFC1918 IPv4")
        if len(set(addresses)) != len(addresses):
            raise ValueError("managed worker endpoints must be distinct")


def _edges(
    service: str, endpoints: WorkerPolicyEndpoints | None
) -> tuple[tuple[str, str, str, str, int], ...]:
    suffix = _WORKERS.get(service)
    if suffix is None:
        raise ValueError("unknown synthetic worker")
    if endpoints is not None:
        return (
            (
                "rpc",
                WORKER_RPC_INTERFACE,
                endpoints.rpc_worker,
                endpoints.rpc_peer,
                FIXTURE_RPC_PORT,
            ),
            ("db", WORKER_DB_INTERFACE, endpoints.db_worker, endpoints.db_peer, _DATABASE_PORT),
        )
    return (
        ("rpc", WORKER_RPC_INTERFACE, f"192.0.2.{suffix}", FIXTURE_RPC_HOST, FIXTURE_RPC_PORT),
        ("db", WORKER_DB_INTERFACE, f"198.51.100.{suffix}", _DATABASE_HOST, _DATABASE_PORT),
    )


def _match(left: object, right: object) -> dict[str, Any]:
    return {"match": {"op": "==", "left": left, "right": right}}


def _payload(protocol: str, field: str) -> dict[str, object]:
    return {"payload": {"protocol": protocol, "field": field}}


def worker_policy_document(service: str, *, endpoints: WorkerPolicyEndpoints | None = None) -> str:
    """Render the complete nftables transaction for a named synthetic worker."""
    table = {"family": "inet", "table": WORKER_POLICY_TABLE}
    commands: list[dict[str, Any]] = [
        {"add": {"table": {"family": "inet", "name": WORKER_POLICY_TABLE}}}
    ]
    commands.extend(
        {
            "add": {
                "chain": {
                    **table,
                    "name": chain,
                    "hook": chain,
                    "type": "filter",
                    "prio": 0,
                    "policy": "drop",
                }
            }
        }
        for chain in _CHAINS
    )

    def rule(chain: str, name: str, expressions: list[dict[str, Any]], verdict: str) -> None:
        commands.append(
            {
                "add": {
                    "rule": {
                        **table,
                        "chain": chain,
                        "comment": name,
                        "expr": [*expressions, {"counter": None}, {verdict: None}],
                    }
                }
            }
        )

    edges = _edges(service, endpoints)
    for label, interface, worker, peer, port in edges:
        rule(
            "input",
            f"input_{label}_reply",
            [
                _match({"meta": {"key": "iifname"}}, interface),
                _match(_payload("ip", "saddr"), peer),
                _match(_payload("ip", "daddr"), worker),
                _match(_payload("tcp", "sport"), port),
                _match({"ct": {"key": "state"}}, "established"),
            ],
            "accept",
        )
    rule("input", "input_drop", [], "drop")
    for label, interface, worker, peer, port in edges:
        rule(
            "output",
            f"output_{label}",
            [
                _match({"meta": {"key": "oifname"}}, interface),
                _match(_payload("ip", "saddr"), worker),
                _match(_payload("ip", "daddr"), peer),
                _match(_payload("tcp", "dport"), port),
            ],
            "accept",
        )
    rule("output", "output_drop", [], "drop")
    rule("forward", "forward_drop", [], "drop")
    return json.dumps({"nftables": commands})


def _verify(value: str, expected: dict[str, Any]) -> dict[str, int]:
    try:
        parsed: object = json.loads(value)
    except ValueError:
        raise FixtureBoundaryError("invalid worker policy JSON") from None
    require(isinstance(parsed, dict), "invalid worker policy")
    document = cast(dict[str, Any], parsed)
    require(set(document) == {"nftables"}, "invalid worker policy")
    entries = document["nftables"]
    require(isinstance(entries, list), "invalid worker policy entries")
    observed: dict[str, list[dict[str, Any]]] = {"table": [], "chain": [], "rule": []}
    counters: dict[str, int] = {}
    for raw_entry in cast(list[Any], entries):
        entry = cast(dict[str, Any], raw_entry)
        require(isinstance(raw_entry, dict) and len(entry) == 1, "invalid worker policy entry")
        kind, raw = next(iter(entry.items()))
        if kind == "metainfo":
            continue
        require(kind in observed and isinstance(raw, dict), "unexpected worker policy object")
        item = {k: v for k, v in cast(dict[str, Any], raw).items() if k != "handle"}
        if kind == "rule":
            comment = item.get("comment")
            expressions = item.get("expr")
            require(isinstance(comment, str) and comment not in counters, "invalid worker rule")
            require(isinstance(expressions, list), "invalid worker rule expressions")
            normal: list[dict[str, Any]] = []
            for raw_expression in cast(list[Any], expressions):
                require(isinstance(raw_expression, dict), "invalid worker rule expression")
                expression = cast(dict[str, Any], raw_expression)
                if "counter" in expression:
                    raw_counter = expression["counter"]
                    counter = cast(dict[str, Any], raw_counter)
                    require(
                        set(expression) == {"counter"}
                        and isinstance(raw_counter, dict)
                        and set(counter) == {"packets", "bytes"}
                        and type(counter["packets"]) is int
                        and type(counter["bytes"]) is int
                        and counter["packets"] >= 0
                        and counter["bytes"] >= 0
                        and comment not in counters,
                        "invalid worker policy counter",
                    )
                    counters[cast(str, comment)] = cast(int, counter["packets"])
                    normal.append({"counter": None})
                else:
                    normal.append(expression)
            require(comment in counters, "missing worker policy counter")
            item["expr"] = normal
        observed[kind].append(item)

    required: dict[str, list[dict[str, Any]]] = {"table": [], "chain": [], "rule": []}
    for command in cast(list[dict[str, Any]], expected["nftables"]):
        kind, item = next(iter(cast(dict[str, Any], command["add"]).items()))
        required[kind].append(item)
    require(observed == required, "worker policy differs from the fixed model")
    return counters


def validate_worker_policy_readback(
    value: str, service: str, *, endpoints: WorkerPolicyEndpoints | None = None
) -> dict[str, int]:
    """Check installed kernel rules and return packet counters for the fixed rule names."""
    return _verify(value, json.loads(worker_policy_document(service, endpoints=endpoints)))


def worker_policy_source(service: str, *, endpoints: WorkerPolicyEndpoints | None = None) -> str:
    """Build a standalone entrypoint for the owned worker namespace anchor."""
    return (
        "import json, pathlib, signal, subprocess\nfrom typing import Any, cast\n"
        f"TABLE = {WORKER_POLICY_TABLE!r}\n"
        f"EDGES = {_edges(service, endpoints)!r}\n"
        f"EXPECTED = json.loads({worker_policy_document(service, endpoints=endpoints)!r})\n"
        "FixtureBoundaryError = RuntimeError\n"
        "def require(condition, message):\n    if not condition: raise RuntimeError(message)\n"
        + inspect.getsource(_verify)
        + r"""
ready = pathlib.Path("/tmp/worker-policy-ready")
ready.unlink(missing_ok=True)
for _, interface, worker, peer, _ in EDGES:
    route = json.loads(subprocess.check_output(["ip", "-j", "-4", "route", "get", peer], timeout=5))
    require(len(route) == 1 and route[0].get("dev") == interface
            and route[0].get("prefsrc") == worker, "worker fixture route changed")
transaction = json.loads(pathlib.Path("/fixture/worker-rules.json").read_text())
require(transaction == EXPECTED, "worker rule file changed")
readback = ["nft", "--json", "list", "table", "inet", TABLE]
prior = subprocess.run(readback, capture_output=True, text=True, timeout=5, check=False)
if prior.returncode == 0:
    _verify(prior.stdout, EXPECTED)
    transaction["nftables"].insert(0, {"delete": {"table": {"family": "inet", "name": TABLE}}})
body = json.dumps(transaction)
subprocess.run(["nft", "--json", "--check", "--file", "-"], input=body, text=True, check=True, timeout=5)
subprocess.run(["nft", "--json", "--file", "-"], input=body, text=True, check=True, timeout=5)
_verify(subprocess.check_output(readback, text=True, timeout=5), EXPECTED)
ready.write_text("ready")
signal.pause()
"""
    )
