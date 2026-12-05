from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import traceback
from pathlib import Path

from dotenv import load_dotenv

from .pipeline import run
from .settings import Settings


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Agente automático Chocolícia v2")
    parser.add_argument("--kind", choices=("recipe", "tip"), required=True)
    parser.add_argument("--topic", default="automatico")
    args = parser.parse_args()

    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    output_dir = Path("output")
    output_dir.mkdir(exist_ok=True)

    try:
        settings = Settings.from_env()
        result = run(settings, args.kind, args.topic)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        (output_dir / f"{args.kind}-last-result.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return 0
    except Exception as exc:
        failure = {
            "status": "failed",
            "kind": args.kind,
            "error_type": type(exc).__name__,
            "error": str(exc),
        }
        print(json.dumps(failure, ensure_ascii=False, indent=2), file=sys.stderr)
        (output_dir / f"{args.kind}-last-result.json").write_text(
            json.dumps(failure, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
