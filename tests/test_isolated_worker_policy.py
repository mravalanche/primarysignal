"""Verify fixed worker egress intent and strict kernel-model readback."""

import json
from typing import Any, cast

import pytest
from scripts.isolated_worker_policy import (
    WORKER_POLICY_TABLE,
    WorkerPolicyEndpoints,
    validate_worker_policy_readback,
    worker_policy_document,
    worker_policy_source,
)
from scripts.publication_smoke_fixture import FixtureBoundaryError


def _readback(service: str, *, endpoints: WorkerPolicyEndpoints | None = None) -> dict[str, Any]:
    commands = json.loads(worker_policy_document(service, endpoints=endpoints))["nftables"]
    objects: list[dict[str, Any]] = [{"metainfo": {"version": "fixture"}}]
    for handle, command in enumerate(commands, start=1):
        kind, item = next(iter(command["add"].items()))
        item["handle"] = handle
        if kind == "rule":
            for expr in item["expr"]:
                if "counter" in expr:
                    expr["counter"] = {"packets": handle, "bytes": handle * 80}
        objects.append({kind: item})
    return {"nftables": objects}


@pytest.mark.parametrize("service,suffix", [("feed_processor", 11), ("article_processor", 12)])
def test_worker_policy_has_only_the_two_fixed_directional_edges(service: str, suffix: int) -> None:
    document = _readback(service)
    objects = document["nftables"]
    assert [item["table"]["name"] for item in objects if "table" in item] == [WORKER_POLICY_TABLE]
    assert [
        (item["chain"]["hook"], item["chain"]["policy"]) for item in objects if "chain" in item
    ] == [("input", "drop"), ("output", "drop"), ("forward", "drop")]
    rules = {item["rule"]["comment"]: item["rule"]["expr"] for item in objects if "rule" in item}
    for label, interface, worker, peer, port in (
        ("rpc", "rpc0", f"192.0.2.{suffix}", "192.0.2.10", 8765),
        ("db", "db0", f"198.51.100.{suffix}", "198.51.100.10", 5432),
    ):
        out = rules.pop(f"output_{label}")
        assert [expr["match"]["right"] for expr in out[:-2]] == [interface, worker, peer, port]
        assert out[-1] == {"accept": None}
        reply = rules.pop(f"input_{label}_reply")
        assert [expr["match"]["right"] for expr in reply[:-2]] == [
            interface,
            peer,
            worker,
            port,
            "established",
        ]
        assert reply[-1] == {"accept": None}
    assert set(rules) == {"input_drop", "output_drop", "forward_drop"}
    assert all(expr[-1] == {"drop": None} for expr in rules.values())
    counts = validate_worker_policy_readback(json.dumps(document), service)
    assert len(counts) == 7 and all(count > 0 for count in counts.values())
    compile(worker_policy_source(service), "worker-policy-fixture", "exec")


@pytest.mark.parametrize(
    "drift",
    ["policy", "interface", "port", "unrestricted", "rule_order", "unknown", "counter", "missing"],
)
def test_worker_policy_readback_fails_closed_on_drift(drift: str) -> None:
    document = _readback("feed_processor")
    objects = document["nftables"]
    rule = next(
        item["rule"] for item in objects if item.get("rule", {}).get("comment") == "output_db"
    )
    if drift == "policy":
        next(item["chain"] for item in objects if "chain" in item)["policy"] = "accept"
    elif drift == "interface":
        rule["expr"][0]["match"]["right"] = "other0"
    elif drift == "port":
        rule["expr"][3]["match"]["right"] = 53
    elif drift == "unrestricted":
        rule["expr"] = rule["expr"][-2:]
    elif drift == "rule_order":
        objects[-1], objects[-2] = objects[-2], objects[-1]
    elif drift == "unknown":
        objects.append({"set": {"name": "unexpected"}})
    elif drift == "counter":
        rule["expr"][-2]["counter"]["packets"] = False
    else:
        objects.pop()
    with pytest.raises(FixtureBoundaryError):
        validate_worker_policy_readback(json.dumps(document), "feed_processor")


def test_worker_policy_is_pinned_to_one_named_namespace() -> None:
    with pytest.raises(ValueError, match="unknown synthetic worker"):
        worker_policy_document("other_worker")
    with pytest.raises(FixtureBoundaryError):
        validate_worker_policy_readback(
            json.dumps(_readback("feed_processor")), "article_processor"
        )


def test_managed_policy_pins_private_worker_and_peer_addresses() -> None:
    endpoints = WorkerPolicyEndpoints(
        rpc_worker="10.99.0.11",
        rpc_peer="10.99.0.10",
        db_worker="172.30.0.11",
        db_peer="172.30.0.10",
    )
    service = "feed_processor"
    document = _readback(service, endpoints=endpoints)
    rules = {
        item["rule"]["comment"]: item["rule"]["expr"]
        for item in document["nftables"]
        if "rule" in item
    }
    for label, interface, own, peer, port in (
        ("rpc", "rpc0", endpoints.rpc_worker, endpoints.rpc_peer, 8765),
        ("db", "db0", endpoints.db_worker, endpoints.db_peer, 5432),
    ):
        outbound = rules[f"output_{label}"]
        assert [expr["match"]["right"] for expr in outbound[:-2]] == [interface, own, peer, port]
        inbound = rules[f"input_{label}_reply"]
        assert [expr["match"]["right"] for expr in inbound[:-2]] == [
            interface,
            peer,
            own,
            port,
            "established",
        ]
    assert (
        len(validate_worker_policy_readback(json.dumps(document), service, endpoints=endpoints))
        == 7
    )
    with pytest.raises(FixtureBoundaryError, match="differs from the fixed model"):
        validate_worker_policy_readback(json.dumps(document), service)
    with pytest.raises(FixtureBoundaryError, match="differs from the fixed model"):
        validate_worker_policy_readback(
            json.dumps(_readback(service)), service, endpoints=endpoints
        )
    source = worker_policy_source(service, endpoints=endpoints)
    assert repr(("rpc", "rpc0", endpoints.rpc_worker, endpoints.rpc_peer, 8765)) in source
    assert repr(("db", "db0", endpoints.db_worker, endpoints.db_peer, 5432)) in source
    compile(source, "managed-worker-policy-fixture", "exec")


@pytest.mark.parametrize(
    "endpoint",
    [
        "192.0.2.10",
        "100.64.0.1",
        "8.8.8.8",
        "127.0.0.1",
        "169.254.1.1",
        "::ffff:192.168.0.1",
        "db.example.test",
        "10.0.0.1/32",
        "010.0.0.1",
        "10.0.0.1 ",
        "10.1",
        167772161,
        b"10.0.0.1",
    ],
)
def test_managed_policy_rejects_noncanonical_or_non_rfc1918_endpoints(endpoint: object) -> None:
    with pytest.raises(ValueError, match="canonical RFC1918 IPv4"):
        WorkerPolicyEndpoints(
            rpc_worker="10.99.0.11",
            rpc_peer=cast(str, endpoint),
            db_worker="172.30.0.11",
            db_peer="172.30.0.10",
        )


def test_managed_policy_requires_distinct_endpoints() -> None:
    with pytest.raises(ValueError, match="must be distinct"):
        WorkerPolicyEndpoints(
            rpc_worker="10.99.0.11",
            rpc_peer="10.99.0.11",
            db_worker="172.30.0.11",
            db_peer="172.30.0.10",
        )
