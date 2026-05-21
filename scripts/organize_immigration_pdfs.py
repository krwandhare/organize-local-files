#!/usr/bin/env python3
"""
Immigration PDF Organizer

Classifies a folder of unstructured immigration PDFs by document type,
extracts the most relevant date(s), renames them, and copies each into
the matching subfolder under the target directory.

Filename format:
  YYYY-MM-DD_to_YYYY-MM-DD_DocType_Description.pdf   (validity range found)
  YYYY-MM-DD_DocType_Description.pdf                  (single date only)

Validity ranges are resolved in this priority order:
  1. The source filename (e.g. LTI_2015_12_23_to_2016_09_06_I797.pdf).
  2. A 'Valid from X to Y' line found in the extracted text.
  3. Single-date fallback (notice/issue/approval date).

- Read-only on the source folder (uses copy, not move).
- --dry-run prints planned actions without touching files.
- Unrecognized files go to 00_Needs_Review/ for manual triage.
- Use -v / --verbose to see which keyword matched each classification.
"""

from __future__ import annotations

import argparse
import logging
import re
import shutil
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Optional

try:
    import pdfplumber
except ImportError:
    sys.exit("Missing dependency. Install with: pip install pdfplumber python-dateutil")

try:
    from dateutil import parser as dateparser
except ImportError:
    sys.exit("Missing dependency. Install with: pip install pdfplumber python-dateutil")


# ---------------------------------------------------------------------------
# Classification rules
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DocRule:
    folder: str
    doc_type: str
    description: str
    keywords: tuple[str, ...]
    must_include: tuple[str, ...] = ()


RULES: list[DocRule] = [
    DocRule("03_I140_Greencard", "I-797", "I140_Approval_Notice",
            keywords=("i-797", "i797", "notice of action", "approval notice"),
            must_include=("i-140",)),
    DocRule("03_I140_Greencard", "I-797", "I485_Approval_Notice",
            keywords=("i-797", "i797", "notice of action", "approval notice"),
            must_include=("i-485",)),
    DocRule("03_I140_Greencard", "I-797", "EAD_Approval_Notice",
            keywords=("i-797", "i797", "notice of action", "approval notice"),
            must_include=("i-765",)),

    DocRule("02_H1B_History", "I-797", "H1B_Approval_Notice",
            keywords=("i-797", "i797", "notice of action",
                      "approval notice", "receipt notice")),

    DocRule("03_I140_Greencard", "I-140", "Immigrant_Petition",
            keywords=("i-140", "immigrant petition for alien worker")),
    DocRule("02_H1B_History", "LCA", "Labor_Condition_Application",
            keywords=("labor condition application", "eta-9035",
                      "eta 9035", "form 9035")),
    DocRule("03_I140_Greencard", "PERM", "Form_9089_Labor_Cert",
            keywords=("eta form 9089", "form 9089",
                      "permanent labor certification", "perm application")),
    DocRule("03_I140_Greencard", "I-485", "Adjustment_of_Status",
            keywords=("form i-485", "i-485 application",
                      "application to register permanent residence")),
    DocRule("03_I140_Greencard", "EAD", "Employment_Authorization",
            keywords=("i-765", "form i-766",
                      "employment authorization document")),
    DocRule("03_I140_Greencard", "AP", "Advance_Parole",
            keywords=("advance parole", "i-131")),

    DocRule("08_Current_Status_I94", "I-94", "Arrival_Departure_Record",
            keywords=("i-94", "arrival/departure record", "admission number")),

    DocRule("07_F1_Backup_Trine", "I-20", "Trine_F1_I20",
            keywords=("form i-20", "trine university",
                      "certificate of eligibility for nonimmigrant student")),
    DocRule("07_F1_Backup_Trine", "CPT-OPT", "Practical_Training",
            keywords=("optional practical training",
                      "curricular practical training", " cpt ", " opt ")),
    DocRule("07_F1_Backup_Trine", "SEVIS", "SEVIS_Fee",
            keywords=("sevis", "i-901")),

    DocRule("01_Identity_Documents", "Passport", "Passport_Bio_Page",
            keywords=("republic of india", "passport no",
                      "p<ind", "passport number", "passport")),
    DocRule("01_Identity_Documents", "DriversLicense", "Drivers_License",
            keywords=("driver license", "driver's license",
                      "department of motor vehicles", "class c license")),
    DocRule("01_Identity_Documents", "SSN", "Social_Security_Card",
            keywords=("social security administration",
                      "social security card", "social security number")),
    DocRule("01_Identity_Documents", "BirthCert", "Birth_Certificate",
            keywords=("birth certificate", "certificate of birth")),
    DocRule("01_Identity_Documents", "MarriageCert", "Marriage_Certificate",
            keywords=("marriage certificate", "certificate of marriage")),

    DocRule("04_Oracle_Employment_Separation", "Separation", "Separation_Agreement",
            keywords=("separation agreement", "severance agreement",
                      "rif notice", "reduction in force",
                      "termination of employment", "release of claims")),
    DocRule("04_Oracle_Employment_Separation", "Employment", "Employment_Document",
            keywords=("offer of employment", "employment agreement",
                      "stock option agreement", "rsu grant",
                      "performance review")),

    DocRule("05_Financial_Tax", "W-2", "Wage_Tax_Statement",
            keywords=("w-2", "wage and tax statement", "form w-2")),
    DocRule("05_Financial_Tax", "1040", "Federal_Tax_Return",
            keywords=("form 1040", "u.s. individual income tax return")),
    DocRule("05_Financial_Tax", "1099", "1099_Form",
            keywords=("form 1099", "1099-misc", "1099-nec", "1099-int")),
    DocRule("05_Financial_Tax", "Paystub", "Pay_Statement",
            keywords=("pay statement", "earnings statement",
                      "pay stub", "paystub")),
    DocRule("05_Financial_Tax", "BankStatement", "Bank_Statement",
            keywords=("account statement", "bank statement",
                      "statement period", "beginning balance")),

    DocRule("06_Education_Credentials", "Transcript", "Academic_Transcript",
            keywords=("transcript", "academic record", "grade report",
                      "official transcript")),
    DocRule("06_Education_Credentials", "Diploma", "Degree_Diploma",
            keywords=("bachelor of", "master of", "diploma",
                      "degree certificate", "doctor of philosophy",
                      "has conferred")),
    DocRule("06_Education_Credentials", "Evaluation", "Credential_Evaluation",
            keywords=("credential evaluation", "wes evaluation",
                      "world education services", "ece evaluation",
                      "course-by-course")),

    DocRule("09_Prior_Attorney_Communications", "Attorney", "Legal_Correspondence",
            keywords=("attorney at law", "esq.", "law firm",
                      "fragomen", "berry appleman",
                      "counsel for petitioner")),

    DocRule("10_Job_Search_2026", "Resume", "Resume_CV",
            keywords=("curriculum vitae", "professional summary",
                      "work experience", "resume")),
    DocRule("10_Job_Search_2026", "CoverLetter", "Cover_Letter",
            keywords=("cover letter", "dear hiring manager",
                      "i am writing to apply")),
    DocRule("10_Job_Search_2026", "OfferLetter", "Offer_Letter",
            keywords=("offer letter", "offer of employment",
                      "we are pleased to offer")),
]

UNCLASSIFIED_FOLDER = "00_Needs_Review"


# ---------------------------------------------------------------------------
# Date extraction
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DocDates:
    primary: Optional[date]
    valid_until: Optional[date]


DATE_LABEL_PATTERNS: tuple[str, ...] = (
    r"(?:notice|approval|issue[d]?|received|priority)\s*date[:\s]+"
    r"([A-Za-z0-9,\-/\s]{8,25})",
    r"date\s*of\s*(?:issue|birth|approval|notice)[:\s]+([A-Za-z0-9,\-/\s]{8,25})",
)

DATE_REGEX = re.compile(
    r"\b("
    r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
    r"|\d{4}[/-]\d{1,2}[/-]\d{1,2}"
    r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)"
    r"[a-z]*\.?\s+\d{1,2},?\s+\d{4}"
    r"|\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)"
    r"[a-z]*\.?\s+\d{4}"
    r")\b",
    re.IGNORECASE,
)

# A filename-encoded validity range, e.g.
#   LTI_2015_12_23_to_2016_09_06_I797.pdf
#   passport_2018-04-15_thru_2028-04-14.pdf
# Year must come first. Accepts -, _, or / as date separators, and
# 'to' / 'thru' / 'through' / '-' as the range connector.
FILENAME_RANGE_PATTERN = re.compile(
    r"(\d{4})[-_/](\d{1,2})[-_/](\d{1,2})"
    r"[_\s\-]+(?:to|thru|through|-)[_\s\-]+"
    r"(\d{4})[-_/](\d{1,2})[-_/](\d{1,2})",
    re.IGNORECASE,
)

# Text-based validity range: anchor on 'valid from' and grab the next two dates.
VALIDITY_ANCHOR = re.compile(r"valid\s+from", re.IGNORECASE)
VALIDITY_WINDOW_CHARS = 300
VALIDITY_MAX_SPAN_DAYS = 365 * 10


def _parse_one(raw: str) -> Optional[date]:
    raw = raw.strip(" ,.;")
    try:
        parsed = dateparser.parse(raw, fuzzy=False, dayfirst=False)
    except (ValueError, TypeError, OverflowError):
        return None
    if parsed is None:
        return None
    d = parsed.date()
    return d if 1950 <= d.year <= 2100 else None


def _validate_range(valid_from: date, valid_until: date) -> bool:
    if valid_from > valid_until:
        return False
    if (valid_until - valid_from).days > VALIDITY_MAX_SPAN_DAYS:
        return False
    return True


def extract_range_from_filename(filename: str) -> tuple[Optional[date], Optional[date]]:
    """Extract a YYYY-MM-DD_to_YYYY-MM-DD pattern from the source filename."""
    m = FILENAME_RANGE_PATTERN.search(filename)
    if not m:
        return (None, None)
    try:
        valid_from = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        valid_until = date(int(m.group(4)), int(m.group(5)), int(m.group(6)))
    except ValueError:
        return (None, None)
    if _validate_range(valid_from, valid_until):
        return (valid_from, valid_until)
    return (None, None)


def extract_validity_range(text: str) -> tuple[Optional[date], Optional[date]]:
    """Find a 'Valid from X to Y' range in the extracted text."""
    for m in VALIDITY_ANCHOR.finditer(text):
        snippet = text[m.start():m.start() + VALIDITY_WINDOW_CHARS]
        dates = DATE_REGEX.findall(snippet)
        if len(dates) < 2:
            continue
        valid_from = _parse_one(dates[0])
        valid_until = _parse_one(dates[1])
        if valid_from and valid_until and _validate_range(valid_from, valid_until):
            return (valid_from, valid_until)
    return (None, None)


def extract_dates(text: str, filename: str = "") -> DocDates:
    """Resolve dates by filename hint → text range → single date, in that order."""
    # 1. Filename hint — most reliable when the user already encoded the range.
    valid_from, valid_until = extract_range_from_filename(filename)
    if valid_from and valid_until:
        logging.debug("Validity range from filename: %s to %s", valid_from, valid_until)
        return DocDates(primary=valid_from, valid_until=valid_until)

    # 2. Text-based 'Valid from X to Y'.
    valid_from, valid_until = extract_validity_range(text)
    if valid_from and valid_until:
        logging.debug("Validity range from text: %s to %s", valid_from, valid_until)
        return DocDates(primary=valid_from, valid_until=valid_until)

    # 3. Single-date fallback.
    candidates: list[str] = []
    lowered = text.lower()
    for pat in DATE_LABEL_PATTERNS:
        for m in re.finditer(pat, lowered):
            candidates.append(m.group(1))
    candidates.extend(DATE_REGEX.findall(text))

    max_year = datetime.now().year + 1
    for raw in candidates:
        d = _parse_one(raw)
        if d and d.year <= max_year:
            return DocDates(primary=d, valid_until=None)

    return DocDates(primary=None, valid_until=None)


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

def classify(text: str) -> Optional[DocRule]:
    lowered = text.lower()
    for rule in RULES:
        if rule.must_include and not all(k in lowered for k in rule.must_include):
            continue
        for kw in rule.keywords:
            if kw in lowered:
                logging.debug("Matched %s/%s on keyword %r",
                              rule.folder, rule.doc_type, kw)
                return rule
    return None


# ---------------------------------------------------------------------------
# PDF text extraction
# ---------------------------------------------------------------------------

def extract_text(pdf_path: Path, max_pages: Optional[int] = None) -> str:
    """Extract text from all pages (or first N if specified). Returns '' on failure."""
    try:
        with pdfplumber.open(pdf_path) as pdf:
            pages = pdf.pages if max_pages is None else pdf.pages[:max_pages]
            return "\n".join((p.extract_text() or "") for p in pages)
    except Exception as exc:
        logging.warning("Could not read %s: %s", pdf_path.name, exc)
        return ""


# ---------------------------------------------------------------------------
# Filename / destination handling
# ---------------------------------------------------------------------------

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize(value: str) -> str:
    return _INVALID_FILENAME_CHARS.sub("_", value).strip(" .")


def _format_date_part(dates: DocDates) -> str:
    primary = dates.primary.isoformat() if dates.primary else "0000-00-00"
    if dates.valid_until:
        return f"{primary}_to_{dates.valid_until.isoformat()}"
    return primary


def build_dest_path(target_root: Path, rule: DocRule, dates: DocDates) -> Path:
    date_part = _format_date_part(dates)
    name = f"{date_part}_{sanitize(rule.doc_type)}_{sanitize(rule.description)}.pdf"
    folder = target_root / rule.folder
    return _disambiguate(folder / name)


def build_unclassified_path(target_root: Path, original: Path) -> Path:
    folder = target_root / UNCLASSIFIED_FOLDER
    return _disambiguate(folder / original.name)


def _disambiguate(candidate: Path) -> Path:
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    counter = 2
    while True:
        new_path = candidate.with_name(f"{stem}_v{counter}{suffix}")
        if not new_path.exists():
            return new_path
        counter += 1


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

def process(source: Path, target: Path, dry_run: bool) -> tuple[int, int, int]:
    pdfs = sorted(p for p in source.iterdir()
                  if p.is_file() and p.suffix.lower() == ".pdf")
    if not pdfs:
        logging.warning("No PDFs found in %s", source)
        return (0, 0, 0)

    logging.info("Found %d PDF(s) in %s", len(pdfs), source)
    classified = unclassified = errors = 0

    for pdf in pdfs:
        try:
            text = extract_text(pdf)
            logging.debug("First 200 chars of %s: %s",
                          pdf.name, text[:200].replace("\n", " "))

            if not text.strip():
                logging.warning("[NO TEXT] %s (likely scanned/image PDF) -> %s",
                                pdf.name, UNCLASSIFIED_FOLDER)
                _copy(pdf, build_unclassified_path(target, pdf), dry_run)
                unclassified += 1
                continue

            rule = classify(text)
            if rule is None:
                logging.info("[UNCLASSIFIED] %s -> %s",
                             pdf.name, UNCLASSIFIED_FOLDER)
                _copy(pdf, build_unclassified_path(target, pdf), dry_run)
                unclassified += 1
                continue

            dates = extract_dates(text, filename=pdf.name)
            dest = build_dest_path(target, rule, dates)

            if dates.primary is None:
                logging.warning("[NO DATE] %s -> %s/%s (placeholder 0000-00-00)",
                                pdf.name, rule.folder, dest.name)
            else:
                logging.info("[OK] %s -> %s/%s",
                             pdf.name, rule.folder, dest.name)

            _copy(pdf, dest, dry_run)
            classified += 1

        except Exception as exc:
            logging.error("[ERROR] %s: %s", pdf.name, exc)
            errors += 1

    logging.info("Summary: classified=%d unclassified=%d errors=%d",
                 classified, unclassified, errors)
    return classified, unclassified, errors


def _copy(src: Path, dst: Path, dry_run: bool) -> None:
    if dry_run:
        logging.debug("DRY-RUN copy %s -> %s", src, dst)
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Classify and rename immigration PDFs into a structured tree.",
    )
    p.add_argument("--source", required=True, type=Path,
                   help="Folder containing the unstructured source PDFs.")
    p.add_argument("--target", required=True, type=Path,
                   help="Target directory containing the 10 subfolders.")
    p.add_argument("--dry-run", action="store_true",
                   help="Log planned actions without copying files.")
    p.add_argument("--log-file", type=Path, default=None,
                   help="Optional log file (in addition to stderr).")
    p.add_argument("--verbose", "-v", action="store_true",
                   help="Enable DEBUG-level logging.")
    return p.parse_args()


def main() -> int:
    args = parse_args()

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if args.log_file:
        handlers.append(logging.FileHandler(args.log_file, encoding="utf-8"))

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=handlers,
    )

    for noisy in ("pdfminer", "pdfplumber"):
        logging.getLogger(noisy).setLevel(logging.ERROR)

    source = args.source.expanduser().resolve()
    target = args.target.expanduser().resolve()

    if not source.is_dir():
        logging.error("Source is not a directory: %s", source)
        return 2
    if not target.is_dir():
        logging.error("Target is not a directory: %s", target)
        return 2

    (target / UNCLASSIFIED_FOLDER).mkdir(exist_ok=True)

    if args.dry_run:
        logging.info("DRY-RUN mode: no files will be copied.")

    _, _, errors = process(source, target, dry_run=args.dry_run)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
