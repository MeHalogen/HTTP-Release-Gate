"""Bounded YAML policies and JUnit evidence. Never copy request data into reports."""
import argparse
from dataclasses import dataclass
import json
import math
from xml.etree import ElementTree as ET

from .request import path, reject_constant


@dataclass(frozen=True)
class Endpoint:
    route: str
    samples: int
    minimum: int
    budget: int | None
    timeout: int
    key: str | None
    expected: tuple = ()


def assertion(value):
    try:
        item = json.loads(value, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        raise ValueError("expect-json must be a JSON scalar") from None
    if type(item) in (dict, list) or (type(item) is float and not math.isfinite(item)):
        raise ValueError("expect-json must be a finite JSON scalar")
    return (item,)  # Distinguish an assertion of null from no assertion.


def integer(value, field, maximum):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{field} must be an integer from 1 to {maximum}")
    return value


def load_policy(filename):
    try:
        import yaml
    except ImportError:
        raise ValueError("YAML requires PyYAML. Install the CLI with pipx or install PyYAML>=6.0.2") from None

    class Loader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            mapping = super().construct_mapping(node, deep)
            if len(mapping) != len(node.value) or any(type(k) is not str for k in mapping):
                raise ValueError("use unique string keys")
            return mapping

    try:
        with open(filename, "rb") as source:
            raw = source.read(65537)
        if len(raw) > 65536:
            raise ValueError("config exceeds 64 KiB")
        for token in yaml.scan(raw):
            if isinstance(token, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken, yaml.tokens.TagToken)):
                raise ValueError("aliases, anchors and explicit tags are unsupported")
        cfg = yaml.load(raw, Loader=Loader)
    except (OSError, yaml.YAMLError, ValueError, OverflowError, RecursionError, TypeError):
        raise ValueError("invalid YAML file, duplicate field or unsupported syntax (64 KiB maximum)") from None
    if type(cfg) is not dict or set(cfg) - {"port", "timeout-ms", "endpoints"}:
        raise ValueError("expected port, optional timeout-ms and endpoints")
    port = integer(cfg.get("port"), "port", 65535)
    timeout = integer(cfg.get("timeout-ms", 2000), "timeout-ms", 60000)
    rows = cfg.get("endpoints")
    if type(rows) is not list or not 1 <= len(rows) <= 20:
        raise ValueError("provide 1 to 20 endpoints")
    endpoints = []
    fields = {"route", "samples", "min-pct", "max-p95-ms", "timeout-ms", "require-key", "expect-json"}
    for row in rows:
        if type(row) is not dict or set(row) - fields or type(row.get("route")) is not str:
            raise ValueError("each endpoint needs a route and supported fields only")
        try:
            route = path(row["route"])
        except argparse.ArgumentTypeError as exc:
            raise ValueError(str(exc)) from None
        key = row.get("require-key")
        if "require-key" in row and (type(key) is not str or not key):
            raise ValueError("require-key must be a nonempty string")
        expected = ()
        if "expect-json" in row:
            if not key or type(row["expect-json"]) is not str:
                raise ValueError("expect-json requires require-key and a quoted JSON scalar")
            expected = assertion(row["expect-json"])
        budget = integer(row["max-p95-ms"], "max-p95-ms", 3600000) if "max-p95-ms" in row else None
        endpoints.append(Endpoint(route, integer(row.get("samples", 20), "samples", 100),
                                  integer(row.get("min-pct", 95), "min-pct", 100), budget,
                                  integer(row.get("timeout-ms", timeout), "timeout-ms", 60000),
                                  key, expected))
    return port, endpoints


def write_junit(filename, reports):
    failed = sum(item["decision"] != "pass" for item in reports)
    root = ET.Element("testsuite", name="HTTP Release Gate", tests=str(len(reports)),
                      failures=str(failed), errors="0", skipped="0")
    for index, item in enumerate(reports, 1):
        case = ET.SubElement(root, "testcase", classname="http_release_gate",
                             name=f"endpoint-{index}", time=str(sum(item["durations_ms"]) / 1000))
        if item["decision"] != "pass":
            ET.SubElement(case, "failure", message=item["explanation"]).text = json.dumps(item["outcomes"])
    with open(filename, "xb") as output:
        ET.ElementTree(root).write(output, encoding="utf-8", xml_declaration=True)
