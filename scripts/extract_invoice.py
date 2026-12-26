"""Extract structured fields from a PDF invoice using the open-source invoice2data library."""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path


def json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def main():
    parser = argparse.ArgumentParser(description="Extract fields from a PDF invoice to JSON.")
    parser.add_argument("pdf", type=Path, help="Path to the PDF invoice")
    parser.add_argument("--output", type=Path, default=Path("extracted_invoice.json"))
    args = parser.parse_args()

    if not args.pdf.exists() or args.pdf.suffix.lower() != ".pdf":
        raise SystemExit("Please provide an existing PDF invoice file.")

    try:
        from invoice2data import extract_data
    except ImportError as exc:
        raise SystemExit("Install optional parser dependencies first: pip install -r requirements-invoice-parsing.txt") from exc

    result = extract_data(str(args.pdf))
    if not result:
        raise SystemExit("No matching invoice template was found. Check the PDF text and add a supplier template before importing it.")

    args.output.write_text(json.dumps(result, indent=2, default=json_default), encoding="utf-8")
    print(f"Extracted fields saved to: {args.output}")
    print("Please verify the extracted supplier, invoice number, date, amount and currency before using the data.")


if __name__ == "__main__":
    main()
