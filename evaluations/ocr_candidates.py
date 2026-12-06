"""Compare Tesseract page settings on labeled invoice PDFs."""
import argparse
import json
import sys
from pathlib import Path

import pytesseract
from PIL import Image, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" if (ROOT / "backend").exists() else ROOT))
from app import document_text
from app.claim_extraction import extract

FIELDS = (("vendor", "seller_name"), ("invoice_id", "invoice_number"),
          ("date", "issue_date"), ("amount", "total"))


def score(directory: Path, language: str, config: str = "", prefix: str = "", details: bool = False,
          show_text: bool = False, preprocess: str = "none", manifest: Path | None = None) -> dict:
    original = document_text._ocr_image
    counts = {"tp": 0, "fp": 0, "fn": 0, "exact": 0}
    labels_by_file: dict[Path, list[dict]] = {}
    if manifest:
        base = manifest.resolve().parent
        records = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines()
                   if line.strip()]
        if not records:
            raise ValueError(f"Manifest is empty: {manifest}")
        for record in records:
            if not isinstance(record, dict) or not isinstance(record.get("file"), str):
                raise ValueError("Each manifest record must name a relative PDF file")
            file = (base / record["file"]).resolve()
            expected = record.get("expected_claims")
            if (not file.is_relative_to(base) or file.suffix.lower() != ".pdf"
                    or not file.is_file() or not isinstance(expected, list)
                    or any(not isinstance(claim, dict)
                           or claim.get("field_name") not in dict(FIELDS)
                           or "value" not in claim for claim in expected)):
                raise ValueError(f"Invalid or unsupported manifest record: {record.get('file')}")
            if file in labels_by_file:
                raise ValueError(f"Duplicate manifest file: {record['file']}")
            labels_by_file[file] = expected
        files = sorted(labels_by_file)
    else:
        files = sorted(directory.glob(f"{prefix}*.pdf"))
    if language != "production":
        if language == "rapid-ara":
            from rapidocr import EngineType, LangDet, LangRec, ModelType, OCRVersion, RapidOCR

            engine = RapidOCR(params={
                "Det.engine_type": EngineType.ONNXRUNTIME,
                "Det.lang_type": LangDet.MULTI,
                "Det.ocr_version": OCRVersion.PPOCRV4,
                "Det.model_type": ModelType.MOBILE,
                "Rec.engine_type": EngineType.ONNXRUNTIME,
                "Rec.lang_type": LangRec.ARABIC,
                "Rec.ocr_version": OCRVersion.PPOCRV5,
                "Rec.model_type": ModelType.MOBILE,
            })

            def candidate_ocr(image: Image.Image) -> str:
                if preprocess == "contrast":
                    image = ImageOps.autocontrast(image.convert("L"))
                result = engine(image.convert("RGB"))
                return "\n".join(result.txts or ())
        else:
            def candidate_ocr(image: Image.Image) -> str:
                if preprocess == "contrast":
                    image = ImageOps.autocontrast(image.convert("L"))
                elif preprocess == "upscale":
                    image = image.resize((image.width * 2, image.height * 2), Image.Resampling.LANCZOS)
                elif preprocess == "denoise":
                    image = ImageOps.autocontrast(image.convert("L")).filter(ImageFilter.MedianFilter(3))
                return pytesseract.image_to_string(image, lang=language, config=config, timeout=20)
        document_text._ocr_image = candidate_ocr
    try:
        for file in files:
            if manifest:
                expected = {(claim["field_name"], str(claim["value"]), claim.get("currency"))
                            for claim in labels_by_file[file]}
            else:
                label = json.loads(file.with_suffix(".json").read_text(encoding="utf-8"))["label"]
                expected = {(field, str(label[key]), label["currency"] if field == "amount" else None)
                            for field, key in FIELDS}
            pages, _ = document_text.extract_pages(file.read_bytes(), "application/pdf")
            if show_text:
                print(json.dumps({"file": file.name, "text": pages}, ensure_ascii=False), flush=True)
            found = {(claim["field_name"], str(claim["value"]), claim.get("currency"))
                     for page, text in pages for claim in extract(text, file.stem, file.name, page)
                     if claim["field_name"] in dict(FIELDS)}
            counts["tp"] += len(found & expected)
            counts["fp"] += len(found - expected)
            counts["fn"] += len(expected - found)
            counts["exact"] += int(found == expected)
            if details and found != expected:
                print(json.dumps({"file": file.name, "found": sorted(map(str, found)),
                                  "missing": sorted(map(str, expected - found))}, ensure_ascii=False), flush=True)
    finally:
        document_text._ocr_image = original
    precision = counts["tp"] / (counts["tp"] + counts["fp"]) if counts["tp"] + counts["fp"] else 0
    recall = counts["tp"] / (counts["tp"] + counts["fn"]) if counts["tp"] + counts["fn"] else 0
    return {"mode": language, "config": config, "preprocess": preprocess, "files": len(files), **counts,
            "precision": round(precision, 4), "recall": round(recall, 4),
            "f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path, nargs="?")
    parser.add_argument("--manifest", type=Path,
                        help="JSONL manifest with relative file and expected_claims fields")
    parser.add_argument("--prefix", default="")
    parser.add_argument("--details", action="store_true")
    parser.add_argument("--show-text", action="store_true")
    parser.add_argument("--by-language", action="store_true")
    parser.add_argument("--preprocess", choices=("none", "contrast", "upscale", "denoise"), default="none")
    parser.add_argument("--modes", nargs="+", default=["production", "ara+eng", "ara+eng:6", "ara+eng:11"])
    args = parser.parse_args()
    if args.manifest and args.directory:
        parser.error("use either a directory or --manifest, not both")
    if not args.manifest and not args.directory:
        parser.error("provide a directory or --manifest")
    if args.manifest and (args.prefix or args.by_language):
        parser.error("--prefix and --by-language apply only to sidecar-directory mode")
    for mode in args.modes:
        language, _, psm = mode.partition(":")
        if args.manifest:
            result = score(args.manifest.resolve().parent, language, f"--psm {psm}" if psm else "",
                           details=args.details, show_text=args.show_text,
                           preprocess=args.preprocess, manifest=args.manifest)
            print(json.dumps({"manifest": args.manifest.name, **result}, ensure_ascii=False), flush=True)
        else:
            prefixes = ("en-", "fr-", "ar-") if args.by_language else (args.prefix,)
            for prefix in prefixes:
                result = score(args.directory, language, f"--psm {psm}" if psm else "", prefix,
                               args.details, args.show_text, args.preprocess)
                print(json.dumps({"prefix": prefix, **result}, ensure_ascii=False), flush=True)
