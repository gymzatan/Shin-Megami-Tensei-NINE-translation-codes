from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_TRANSLATED_DIR = SCRIPT_DIR / "translated"
DEFAULT_REVIEW_DIR = SCRIPT_DIR / "review"
DEFAULT_CACHE_DIR = SCRIPT_DIR / "cache"


def _run_step(args: list[str]) -> None:
    subprocess.run(args, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Rebuild cache files from translated JSON and then project review authority onto them."
    )
    parser.add_argument("--translated-dir", type=Path, default=DEFAULT_TRANSLATED_DIR)
    parser.add_argument("--review-dir", type=Path, default=DEFAULT_REVIEW_DIR)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    args = parser.parse_args()

    translated_dir = args.translated_dir.resolve()
    review_dir = args.review_dir.resolve()
    cache_dir = args.cache_dir.resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)

    canonical_cache = cache_dir / "translation_cache.json"
    eve_cache = cache_dir / "EVE_cache.json"
    rl_cache = cache_dir / "RL_cache.json"

    py = sys.executable

    print("Step 1/4: rebuild cache base from translated JSON", flush=True)
    _run_step(
        [
            py,
            str(SCRIPT_DIR / "rebuild_cache_from_extracted.py"),
            "--translated-dir",
            str(translated_dir),
            "--canonical",
            str(canonical_cache),
            "--eve",
            str(eve_cache),
            "--rl",
            str(rl_cache),
        ]
    )

    print("Step 2/4: project review authority into canonical cache", flush=True)
    _run_step(
        [
            py,
            str(SCRIPT_DIR / "sync_review_to_cache.py"),
            "--translated-dir",
            str(translated_dir),
            "--review-dir",
            str(review_dir),
            "--cache",
            str(canonical_cache),
            "--target-cache",
            "canonical",
        ]
    )

    print("Step 3/4: project review authority into EVE cache", flush=True)
    _run_step(
        [
            py,
            str(SCRIPT_DIR / "sync_review_to_cache.py"),
            "--translated-dir",
            str(translated_dir),
            "--review-dir",
            str(review_dir),
            "--cache",
            str(eve_cache),
            "--target-cache",
            "eve",
            "--pattern",
            "EVE.mgp.json",
        ]
    )

    print("Step 4/4: project review authority into RL cache", flush=True)
    _run_step(
        [
            py,
            str(SCRIPT_DIR / "sync_review_to_cache.py"),
            "--translated-dir",
            str(translated_dir),
            "--review-dir",
            str(review_dir),
            "--cache",
            str(rl_cache),
            "--target-cache",
            "rl",
            "--pattern",
            "RL.mgp.json",
        ]
    )

    print("Cache regeneration completed", flush=True)
    print(f"  {canonical_cache}", flush=True)
    print(f"  {eve_cache}", flush=True)
    print(f"  {rl_cache}", flush=True)


if __name__ == "__main__":
    main()
