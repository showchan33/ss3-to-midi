from __future__ import annotations

import argparse

from .converter import convert_ss3_to_midi


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ss3-to-mid")
    parser.add_argument("input", help="Input .ss3 file")
    parser.add_argument("output", help="Output .mid file")
    parser.add_argument(
        "--include-muted",
        action="store_true",
        help="Include SS3 tracks whose 0x17 flag is 01. The default excludes them.",
    )
    args = parser.parse_args(argv)

    convert_ss3_to_midi(args.input, args.output, include_muted=args.include_muted)
    return 0
