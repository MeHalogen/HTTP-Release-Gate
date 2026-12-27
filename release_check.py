"""Compatibility launcher for existing source checkouts and CI scripts."""
from http_release_gate.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
