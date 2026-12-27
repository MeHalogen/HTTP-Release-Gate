"""Validate a loopback request before opening any connection."""
import argparse
from dataclasses import dataclass, field
import json
import os
import re
import ssl


@dataclass(frozen=True)
class Request:
    timeout_ms: int = 2000
    expected: tuple = ()
    tls: ssl.SSLContext | None = None
    authorization: str | None = field(default=None, repr=False)
    body: bytes | None = field(default=None, repr=False)


def path(value):
    if (not value.startswith("/") or value.startswith("//") or
            not value.isascii() or not value.isprintable() or
            any(ch in value for ch in " #") or chr(92) in value or
            re.search(r"%(?![0-9a-fA-F]{2})", value)):
        raise argparse.ArgumentTypeError("use a path such as /products?limit=5 with valid URL encoding")
    return value


def env_value(name):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name):
        raise ValueError("provide an environment variable name")
    value = os.environ.get(name)
    if not value or not value.strip():
        raise ValueError("required environment variable is missing or empty")
    return value


def reject_constant(_):
    raise ValueError("invalid JSON number")


def request_options(args):
    if args.port is None and (args.route or args.auth_env is not None or args.https or
                              args.ca_file is not None or args.method == "POST" or args.json_env is not None):
        raise ValueError("single-route checks, authorization, POST and HTTPS require --port")
    if args.baseline_port is not None and (args.auth_env is not None or args.method == "POST"):
        raise ValueError("authorization and POST require a single target")
    if (args.method == "POST") != (args.json_env is not None):
        raise ValueError("use --method POST and --json-env together")
    authorization = body = tls = None
    if args.auth_env is not None:
        authorization = env_value(args.auth_env)
        if not authorization.isascii() or not authorization.isprintable() or len(authorization) > 8192:
            raise ValueError("Authorization must be a single printable ASCII line of at most 8192 bytes")
    if args.json_env is not None:
        value = env_value(args.json_env)
        try:
            body = value.encode("utf-8")
            if len(body) > 65536:
                raise ValueError
            json.loads(value, parse_constant=reject_constant)
        except (RecursionError, ValueError):
            raise ValueError("POST requires valid JSON of at most 64 KiB") from None
    if args.ca_file is not None and (not args.https or not args.ca_file):
        raise ValueError("--ca-file requires --https and a certificate file")
    if args.https:
        try:
            tls = ssl.create_default_context(cafile=args.ca_file)
        except (OSError, ValueError):
            raise ValueError("could not load TLS trust settings") from None
    return Request(tls=tls, authorization=authorization, body=body)
