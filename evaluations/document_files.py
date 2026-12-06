"""Score labeled PDF/image extraction with the production document parser."""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" if (ROOT / "backend").exists() else ROOT))
from app.claim_extraction import extract
from app.document_text import DocumentParsingError, extract_pages

MIME_TYPES = {".pdf": "application/pdf", ".png": "image/png",
              ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
FIELDS = {"vendor", "invoice_id", "date", "amount", "payment_amount",
          "category", "manager_approval", "payment_status"}


def fact_key(claim: dict) -> tuple[str, str, str | None]:
    value = claim["value"]
    if isinstance(value, bool):
        value = str(value).lower()
    return claim["field_name"], str(value).strip(), claim.get("currency")


def score_files(manifest: Path) -> dict:
    base = manifest.resolve().parent
    # Windows PowerShell 5 writes UTF-8 with a BOM for Set-Content -Encoding utf8.
    records = [json.loads(line) for line in manifest.read_text(encoding="utf-8-sig").splitlines()
               if line.strip()]
    if not records:
        raise ValueError("Manifest is empty")
    totals = Counter()
    cases = []
    for record in records:
        file = (base / record["file"]).resolve()
        if not file.is_relative_to(base) or file.suffix.lower() not in MIME_TYPES:
            raise ValueError(f"Unsupported or out-of-directory file: {record['file']}")
        if not file.is_file() or file.stat().st_size > 10 * 1024 * 1024:
            raise ValueError(f"Missing or oversized file: {record['file']}")
        expected = record["expected_claims"]
        if not isinstance(expected, list) or any(claim.get("field_name") not in FIELDS
                                                 for claim in expected):
            raise ValueError(f"Invalid expected claims: {record['file']}")
        status = "unreadable"
        predicted = []
        try:
            pages, status = extract_pages(file.read_bytes(), MIME_TYPES[file.suffix.lower()])
            predicted = [claim for page, text in pages for claim in extract(text, record["file"],
                                                                            record["file"], page)]
        except DocumentParsingError:
            pass
        gold = Counter(fact_key(claim) for claim in expected)
        found = Counter(fact_key(claim) for claim in predicted if claim["field_name"] in FIELDS)
        matched = sum(min(count, found[key]) for key, count in gold.items())
        totals.update(tp=matched, fp=sum(found.values()) - matched,
                      fn=sum(gold.values()) - matched, exact=int(gold == found))
        cases.append({"file": record["file"], "extraction_status": status,
                      "exact_match": gold == found,
                      "missing": [list(key) for key in (gold - found).elements()],
                      "extra": [list(key) for key in (found - gold).elements()]})
    precision = totals["tp"] / (totals["tp"] + totals["fp"]) if totals["tp"] + totals["fp"] else 0
    recall = totals["tp"] / (totals["tp"] + totals["fn"]) if totals["tp"] + totals["fn"] else 0
    return {"scope": "human-labeled local files; extraction/OCR only, not API decisions or real-world accuracy",
            "file_count": len(cases), "exact_file_rate": round(totals["exact"] / len(cases), 4),
            "precision": round(precision, 4), "recall": round(recall, 4),
            "f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0,
            "true_positive": totals["tp"], "false_positive": totals["fp"],
            "false_negative": totals["fn"], "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="JSONL with relative file and expected_claims")
    args = parser.parse_args()
    print(json.dumps(score_files(args.manifest), indent=2))
