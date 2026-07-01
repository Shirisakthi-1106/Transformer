"""
debug_resume_text.py

Run this against any resume PDF to see EXACTLY what pdfplumber extracted
as raw text, with each line numbered. Use this to diagnose why a heading
like "Skills" isn't being detected — sometimes PDF extraction merges
lines, adds odd spacing, or splits a heading across what looks like one
visual line but is actually two extracted lines.

Usage:
    python debug_resume_text.py "path/to/resume.pdf"
"""

import sys
import pdfplumber

if len(sys.argv) != 2:
    print("Usage: python debug_resume_text.py <path_to_resume.pdf>")
    sys.exit(1)

filepath = sys.argv[1]

with pdfplumber.open(filepath) as pdf:
    for page_num, page in enumerate(pdf.pages, 1):
        text = page.extract_text() or ""
        print(f"\n===== PAGE {page_num} =====")
        for i, line in enumerate(text.splitlines(), 1):
            print(f"{i:3}: {repr(line)}")
