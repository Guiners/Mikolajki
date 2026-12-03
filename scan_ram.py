"""Read-only, bounded-memory search for this project's mail traces in a RAM image."""
import argparse
import base64
import json
from pathlib import Path
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("image", type=Path)
    parser.add_argument("--output", type=Path, default=Path("tmp/ram_recovery/hits.json"))
    parser.add_argument("--broad", action="store_true")
    args = parser.parse_args()
    participants = json.loads(Path("losowanie.json").read_text(encoding="utf-8-sig"))
    last_email = list(participants.values())[-1]
    prefix = "Bokiem, sąsiedzie!\n\nWylosowałeś użytkownika: "
    patterns = {
        "draw_utf8": "Wylosowałeś użytkownika:".encode(),
        "draw_utf16": "Wylosowałeś użytkownika:".encode("utf-16-le"),
        "draw_utf32": "Wylosowałeś użytkownika:".encode("utf-32-le"),
        "body_base64": base64.b64encode(prefix.encode())[:32],
        "draw_qp": b"Wylosowa=C5=82e=C5=9B u=C5=BCytkownika:",
        "sender_utf8": b"mikolajkibokiem@wp.pl",
        "sender_utf16": "mikolajkibokiem@wp.pl".encode("utf-16-le"),
        "last_email_utf8": last_email.encode(),
        "last_email_utf16": last_email.encode("utf-16-le"),
    }
    if args.broad:
        patterns = {
            "phrase_prefix_ascii": b"Wylosowa",
            "phrase_prefix_utf16": "Wylosowa".encode("utf-16-le"),
            "body_base64_short": b"Qm9raWVt",
            "python_exe": b"python.exe",
            "python_dll": b"python314.dll",
        }
        patterns.update({f"email_{i}": email.encode() for i, email in enumerate(participants.values())})
    hits = {label: [] for label in patterns}
    last_seen = {label: -1 for label in patterns}
    overlap = max(map(len, patterns.values())) - 1
    size = args.image.stat().st_size
    started = time.monotonic()
    next_report = started + 20
    position = 0
    tail = b""
    with args.image.open("rb") as image:
        while chunk := image.read(16 * 1024 * 1024):
            data = tail + chunk
            base = position - len(tail)
            for label, needle in patterns.items():
                start = 0
                while (match := data.find(needle, start)) >= 0:
                    offset = base + match
                    if offset > last_seen[label]:
                        hits[label].append(offset)
                        last_seen[label] = offset
                    start = match + 1
            position += len(chunk)
            tail = data[-overlap:]
            now = time.monotonic()
            if now >= next_report:
                print(json.dumps({"percent": round(position * 100 / size, 1),
                                  "GiB": round(position / 2**30, 2),
                                  "hits": {key: len(value) for key, value in hits.items()}}), flush=True)
                next_report = now + 20
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"image": str(args.image), "size": size, "hits": hits}, indent=2), encoding="utf-8")
    print(json.dumps({"complete": True, "seconds": round(time.monotonic() - started, 1),
                      "hits": {key: len(value) for key, value in hits.items()}}), flush=True)


if __name__ == "__main__":
    main()
