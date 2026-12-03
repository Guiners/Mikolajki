"""Classify recovered text without printing personal assignments."""
import base64
import json
from pathlib import Path
import quopri
import re


folder = Path("tmp/ram_recovery")
data = json.loads((folder / "hits.json").read_text(encoding="utf-8"))
users = json.loads(Path("losowanie.json").read_text(encoding="utf-8-sig"))
expression = re.compile(r"Wylosowałeś użytkownika:\s*(" + "|".join(map(re.escape, users)) + r")\.")
report = []
summary = {}
with Path(data["image"]).open("rb") as ram:
    for kind in ("draw_utf8", "draw_utf16", "draw_utf32", "draw_qp", "body_base64"):
        concrete = 0
        source = 0
        for offset in data["hits"][kind]:
            ram.seek(offset)
            after = ram.read(2048)
            encoding = {"draw_utf16": "utf-16-le", "draw_utf32": "utf-32-le"}.get(kind, "utf-8")
            if kind == "draw_qp":
                text = quopri.decodestring(after).decode("utf-8", errors="replace")
            elif kind == "body_base64":
                raw = re.match(rb"[A-Za-z0-9+/=\r\n]+", after)
                try:
                    text = base64.b64decode(raw.group()).decode("utf-8", errors="replace") if raw else ""
                except ValueError:
                    text = ""
            else:
                text = after.decode(encoding, errors="replace")
            match = expression.search(text[:256])
            if match:
                concrete += 1
                width = 2 if kind == "draw_utf16" else 4 if kind == "draw_utf32" else 1
                start = max(0, offset - 2048)
                start += (offset - start) % width
                ram.seek(start)
                context = ram.read(8192).decode(encoding, errors="replace")
                emails = [email for email in users.values() if email in context]
                report.append({"offset": offset, "kind": kind, "target": match.group(1),
                               "nearby_participant_emails": emails,
                               "has_to_header": "To:" in context,
                               "has_from_header": "From:" in context,
                               "has_subject": "Subject:" in context,
                               "likely_source_or_chat": any(x in context for x in ("set_content", "assistant", "apply_patch", "role\":", "text\":"))})
            elif "{" in text[:100] or "X" in text[:50]:
                source += 1
        summary[kind] = {"hits": len(data["hits"][kind]), "concrete_nick_in_body": concrete, "template_like": source}
(folder / "candidates.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"summary": summary, "candidate_count": len(report),
                  "distinct_targets": len({r['target'] for r in report}),
                  "candidate_metadata": [{k: v for k, v in r.items() if k not in ('target', 'nearby_participant_emails')}
                                         for r in report]}, ensure_ascii=True))
