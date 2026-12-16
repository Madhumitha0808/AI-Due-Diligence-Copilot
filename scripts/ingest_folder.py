import argparse
import os
import re

from dotenv import load_dotenv

load_dotenv()

from app.ingest import ingest  # noqa: E402

# Expected filename pattern: company_doctype_year.pdf
# Example: apple_10-K_2025.pdf
PATTERN = re.compile(r"^(?P<company>.+?)_(?P<doc_type>.+?)_(?P<year>\d{4})\.pdf$", re.IGNORECASE)


def main():
    parser = argparse.ArgumentParser(description="Ingest all PDFs in a folder.")
    parser.add_argument("folder", help="Folder containing PDF files")
    args = parser.parse_args()

    folder = args.folder
    if not os.path.isdir(folder):
        raise SystemExit(f"Folder not found: {folder}")

    pdfs = [f for f in os.listdir(folder) if f.lower().endswith(".pdf")]
    if not pdfs:
        print("No PDF files found.")
        return

    for name in sorted(pdfs):
        match = PATTERN.match(name)
        if not match:
            print(f"Skipping '{name}' (expected: company_doctype_year.pdf)")
            continue

        company = match.group("company").replace("-", " ").strip()
        doc_type = match.group("doc_type").strip()
        year = int(match.group("year"))
        path = os.path.join(folder, name)

        chunks = ingest(path, company=company, doc_type=doc_type, year=year)
        print(f"Ingested {name}: {chunks} chunks")


if __name__ == "__main__":
    main()
