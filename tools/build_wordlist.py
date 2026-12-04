from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from epubarchiver.turkish import TURKISH_LETTERS, kindle_safe, tr_casefold  # noqa: E402

_ALLOWED = set(TURKISH_LETTERS)


def build(source: Path, target: Path, min_freq: int) -> int:
    freqs: dict[str, int] = {}
    with source.open("r", encoding="utf-8") as handle:
        for line in handle:
            parts = line.split()
            if len(parts) != 2 or not parts[1].isdigit():
                continue
            word = tr_casefold(kindle_safe(parts[0]))
            if word and all(c in _ALLOWED for c in word):
                freqs[word] = freqs.get(word, 0) + int(parts[1])
    kept = {w: f for w, f in freqs.items() if f >= min_freq}
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        for word in sorted(kept):
            handle.write(f"{word}\t{kept[word]}\n")
    return len(kept)


def main() -> None:
    parser = argparse.ArgumentParser(description="FrequencyWords tr_full.txt dosyasından resources/tr_kelimeler.txt üretir.")
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path, default=Path(__file__).resolve().parent.parent / "resources" / "tr_kelimeler.txt")
    parser.add_argument("--min-freq", type=int, default=2)
    args = parser.parse_args()
    count = build(args.source, args.output, args.min_freq)
    print(f"{count} kelime yazıldı: {args.output}")


if __name__ == "__main__":
    main()
