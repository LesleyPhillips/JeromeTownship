import os
# Disable PIR and MKLDNN for better compatibility with OCR fallback
os.environ["FLAGS_enable_pir_in_executor"] = "0"
os.environ["FLAGS_use_mkldnn"] = "0"

import re
import sys
import argparse
import logging
import csv
from pathlib import Path
from datetime import datetime

import numpy as np
from pypdf import PdfReader
import pdfplumber
from paddleocr import PaddleOCR
import pytesseract
from PIL import Image


# -----------------------------
# CONFIGURATION
# -----------------------------
PROGRAM_NAME = "JeromePDFSearch"
PDF_DIR = Path.cwd()

def timestamp():
    """Return timestamp in YYYYMMDD-HHmmSS format."""
    return datetime.now().strftime("%Y%m%d-%H%M%S")

# One timestamp for the entire run
RUNSTAMP = datetime.now().strftime("%Y%m%d-%H%M%S")

# Build logfile name using your format
LOG_FILE = f"{PROGRAM_NAME}-{RUNSTAMP}.log"
# Build csvfile name using your format
CSV_FILE = f"{PROGRAM_NAME}-{RUNSTAMP}.csv"



# Define your keywords here
KEYWORDS = [
    "record of proceedings", "data center", "factual agreement",
    "pledge", "zoning", "levy", "millage", "resolution",
    "ordinance", "variance", "trustee", "budget"
]

# Build a single regex that captures all keywords
KEYWORD_REGEX = re.compile("|".join(KEYWORDS), re.IGNORECASE)

# Initialize OCR

# High accuracy OCR
ocr_primary = PaddleOCR(
    use_textline_orientation=True,
    lang='en'
)

# Safe fallback OCR (no classifier, simpler pipeline)
# Disable MKLDNN before creating fallback OCR
ocr_fallback = PaddleOCR(
    use_textline_orientation=False,
    lang='en'
)

# -----------------------------
# LOGGING SETUP
# -----------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logging.info(f"Log file created: {LOG_FILE}")

# -----------------------------
# MATCHING FUNCTION
# -----------------------------
def find_keywords(text: str):
    """Return a set of matched keywords (case-insensitive)."""
    if not text:
        return set()
    matches = set(m.group(0).lower() for m in KEYWORD_REGEX.finditer(text))
    return matches


# -----------------------------
# LAYER 1 — pypdf
# -----------------------------
def extract_with_pypdf(pdf_path):
    try:
        reader = PdfReader(str(pdf_path))
        for i, page in enumerate(reader.pages):
            text = page.extract_text() or ""
            if text.strip():
                yield i, text, "pypdf"
            else:
                yield i, None, "needs_ocr"
    except Exception as e:
        logging.error(f"pypdf failed on {pdf_path}: {e}")
        return []


# -----------------------------
# LAYER 2 — pdfplumber
# -----------------------------
def extract_with_pdfplumber(pdf_path, page_number):
    try:
        with pdfplumber.open(str(pdf_path)) as pdf:
            page = pdf.pages[page_number]
            text = page.extract_text() or ""
            return text
    except Exception as e:
        logging.error(f"pdfplumber failed on {pdf_path} page {page_number}: {e}")
        return ""


# -----------------------------
# LAYER 3 — OCR (PaddleOCR)
# -----------------------------
def extract_with_ocr(pdf_path, page_number):
    try:
        with pdfplumber.open(str(pdf_path)) as pdf:
            page = pdf.pages[page_number]
            image = page.to_image(resolution=300).original

        img_array = np.array(image)

        text = ""

        # --- Attempt 1: high accuracy OCR ---
        try:
            result = ocr_primary.predict(img_array)
            text = "\n".join([line[1][0] for line in result[0]]) if result and result[0] else ""
            if text.strip():
                return text
        except Exception as e1:
            logging.error(f"OCR primary failed on {pdf_path} page {page_number}: {e1}")

        # --- Attempt 2: fallback OCR ---
        try:
            result = ocr_fallback.predict(img_array)
            text = "\n".join([line[1][0] for line in result[0]]) if result and result[0] else ""
            if text.strip():
                return text
        except Exception as e2:
            logging.error(f"OCR fallback failed on {pdf_path} page {page_number}: {e2}")

        # --- Attempt 3: Tesseract ---
        try:
            pil_img = Image.fromarray(img_array)
            text = pytesseract.image_to_string(pil_img)
            if text.strip():
                logging.info(f"Tesseract succeeded on {pdf_path} page {page_number}")
                return text
        except Exception as e3:
            logging.error(f"Tesseract failed on {pdf_path} page {page_number}: {e3}")

        # --- All attempts failed ---
        return ""

    except Exception as e:
        logging.error(f"OCR wrapper failed on {pdf_path} page {page_number}: {e}")
        return ""


# -----------------------------
# MAIN SEARCH FUNCTION
# -----------------------------
def search_pdf(pdf_path, writer):
    logging.info(f"Scanning: {pdf_path}")

    for page_number, text, source in extract_with_pypdf(pdf_path):

        if source == "pypdf":
            plumber_text = extract_with_pdfplumber(pdf_path, page_number)
            text = plumber_text if plumber_text.strip() else text

        if source == "needs_ocr":
            text = extract_with_ocr(pdf_path, page_number)

        matched = find_keywords(text)

        if matched:

            match = {
                "file": str(pdf_path),
                "page": page_number + 1,
                "source": source,
                "keywords": sorted(matched)
            }
            # add "text_excerpt": text[:500] if you want to include a text snippet in the output

            write_match_row(match, writer)

            logging.info(
                f"  MATCH in {pdf_path.name} page {page_number+1} "
                f"[{source}] — keywords: {', '.join(sorted(matched))}"
            )

            yield match



# -----------------------------
# DIRECTORY WALKER
# -----------------------------
def search_directory(directory, writer):
    """Search all PDFs in a directory recursively."""
    results = []
    directory = Path(directory)
    if not directory.exists():
        logging.error(f"Directory does not exist: {directory}")
        return results
    
    for pdf_file in directory.rglob("*.pdf"):
        for match in search_pdf(pdf_file, writer):
            results.append(match)
    return results


# -----------------------------
# FILE LIST PROCESSOR
# -----------------------------
def search_file_list(file_list_path, writer):
    """Search PDFs listed in a text file (one path per line)."""
    results = []
    file_list_path = Path(file_list_path)
    
    if not file_list_path.exists():
        logging.error(f"File list does not exist: {file_list_path}")
        return results
    
    with open(file_list_path, 'r', encoding='utf-8') as f:
        for line in f:
            pdf_path = Path(line.strip())
            if pdf_path.suffix.lower() == '.pdf' and pdf_path.exists():
                for match in search_pdf(pdf_path, writer):
                    results.append(match)
            else:
                logging.warning(f"Skipping invalid or missing file: {pdf_path}")
    
    return results


# -----------------------------
# MULTIPLE FILES PROCESSOR
# -----------------------------
def search_multiple_files(file_paths, writer):
    """Search multiple PDF files provided as comma-separated paths."""
    results = []
    paths = [p.strip() for p in file_paths.split(',')]
    
    for path_str in paths:
        pdf_path = Path(path_str)
        if pdf_path.exists() and pdf_path.suffix.lower() == '.pdf':
            for match in search_pdf(pdf_path, writer):
                results.append(match)
        else:
            logging.warning(f"Skipping invalid or missing file: {pdf_path}")
    
    return results


# -----------------------------
# CSV LINE WRITER
# -----------------------------
def write_match_row(match, writer):
    row = [match["file"], match["page"]]
    row += [1 if kw in match["keywords"] else 0 for kw in KEYWORDS]
    writer.writerow(row)


# -----------------------------
# CSV SETUP
# -----------------------------
def setup_csv():
    logging.info(f"Writing CSV to: {os.getcwd()}")
    csvfile = open(CSV_FILE, "w", newline="", encoding="utf-8")
    writer = csv.writer(csvfile)
    writer.writerow(["file", "page"] + KEYWORDS)
    return csvfile, writer


# -----------------------------
# GENERAL SETUP
# -----------------------------
def setup():
    """Initialize logging, OCR engines, and parse arguments."""
    logging.info("Starting Jerome Township PDF search...")

    parser = argparse.ArgumentParser(
    description="Search PDF files for keywords using multi-layer extraction",
    formatter_class=argparse.RawDescriptionHelpFormatter,
    epilog="""
Examples:
  # Search a single PDF file
  python JeromePDFSearch.py -f document.pdf
  
  # Search multiple PDF files (comma-separated)
  python JeromePDFSearch.py -m "file1.pdf,file2.pdf,file3.pdf"
  
  # Search all PDFs in a directory
  python JeromePDFSearch.py -d E:\\JeromeTownship
  
  # Search PDFs listed in a text file
  python JeromePDFSearch.py -l filelist.txt
        """
    )
    
    group = parser.add_mutually_exclusive_group(required=False)
    group.add_argument('-f', '--file', type=str, help='Path to a single PDF file')
    group.add_argument('-m', '--multiple', type=str, help='Comma-separated list of PDF file paths')
    group.add_argument('-d', '--directory', type=str, help='Path to directory containing PDFs (searches recursively)')
    group.add_argument('-l', '--list', type=str, help='Path to text file containing list of PDF paths (one per line)')
    
    args = parser.parse_args()

    # Initialize CSV here
    csvfile, writer = setup_csv()

    return args, csvfile, writer

# -----------------------------
# FINALIZATION
# -----------------------------
def finalize(csvfile):
    csvfile.close()
    logging.info(f"CSV closed and written: {CSV_FILE}")

# -----------------------------
# MAIN LOOP
# -----------------------------
def main(args, writer):
    logging.info("Starting.")
    matches = []

    if args.file:
        pdf_path = Path(args.file)
        if pdf_path.exists() and pdf_path.suffix.lower() == '.pdf':
            for match in search_pdf(pdf_path, writer):
                matches.append(match)
        else:
            logging.error(f"Invalid PDF file: {args.file}")

    elif args.multiple:
        for path in args.multiple.split(','):
            pdf_path = Path(path.strip())
            if pdf_path.exists() and pdf_path.suffix.lower() == '.pdf':
                for match in search_pdf(pdf_path, writer):
                    matches.append(match)
            else:
                logging.warning(f"Skipping invalid or missing file: {pdf_path}")

    elif args.list:
        with open(args.list, 'r', encoding='utf-8') as f:
            for line in f:
                pdf_path = Path(line.strip())
                if pdf_path.exists() and pdf_path.suffix.lower() == '.pdf':
                    for match in search_pdf(pdf_path, writer):
                        matches.append(match)
                else:
                    logging.warning(f"Skipping invalid or missing file: {pdf_path}")

    elif args.directory:
        directory = Path(args.directory)
        for pdf_file in directory.rglob("*.pdf"):
            for match in search_pdf(pdf_file, writer):
                matches.append(match)

    else:
        logging.info(f"No arguments provided, using default directory: {PDF_DIR}")
        for pdf_file in PDF_DIR.rglob("*.pdf"):
            for match in search_pdf(pdf_file, writer):
                matches.append(match)

    logging.info(f"Completed. Total matches: {len(matches)}")
    return matches



# -----------------------------
# ENTRY POINT
# -----------------------------
if __name__ == "__main__":
    args, csvfile, writer = setup()
    main(args, writer)
    finalize(csvfile)