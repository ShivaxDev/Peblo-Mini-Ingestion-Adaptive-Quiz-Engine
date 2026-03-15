from __future__ import annotations

import argparse
import os
import re
from pathlib import Path
from typing import Optional

import requests
from pypdf import PdfReader


DRIVE_FILE_ID_RE = re.compile(r"/file/d/([^/]+)/")
DRIVE_CONFIRM_RE = re.compile(r"confirm=([0-9A-Za-z_-]+)")


def file_id_from_drive_url(url: str) -> str:
    m = DRIVE_FILE_ID_RE.search(url)
    if not m:
        raise ValueError(f"Could not parse file id from url: {url}")
    return m.group(1)


def _confirm_token_from_response(resp: requests.Response) -> Optional[str]:
    for k, v in resp.cookies.items():
        if k.startswith("download_warning"):
            return v
    return None


def _confirm_token_from_html(html: str) -> Optional[str]:
    m = DRIVE_CONFIRM_RE.search(html)
    if not m:
        return None
    return m.group(1)


def download_drive_file(url: str, dest_path: Path) -> None:
    file_id = file_id_from_drive_url(url)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    base = "https://drive.google.com/uc"

    params = {"export": "download", "id": file_id}
    resp = session.get(base, params=params, stream=True, timeout=60)
    resp.raise_for_status()

    token = _confirm_token_from_response(resp)
    content_type = (resp.headers.get("Content-Type") or "").lower()
    if not token and "text/html" in content_type:
        # Sometimes the confirm token is embedded in the HTML response.
        html = resp.text
        if "sign in" in html.lower() or "accounts.google.com" in html.lower():
            raise RuntimeError(
                "Google Drive link appears to require sign-in. "
                "Please set the files' sharing to 'Anyone with the link can view' "
                "or provide direct downloadable URLs."
            )
        token = _confirm_token_from_html(html)

    if token:
        params["confirm"] = token
        resp = session.get(base, params=params, stream=True, timeout=60)
        resp.raise_for_status()

    with open(dest_path, "wb") as f:
        for chunk in resp.iter_content(chunk_size=1024 * 1024):
            if chunk:
                f.write(chunk)


def main() -> None:
    parser = argparse.ArgumentParser(description="Download Peblo PDFs from Google Drive links.")
    parser.add_argument("--out-dir", default="data", help="Output directory (default: data)")
    parser.add_argument(
        "--grammar-url",
        default="https://drive.google.com/file/d/1LBySxIIbIY1sDlQesUjQdOZPQM61P4Qm/view?usp=drive_link",
    )
    parser.add_argument(
        "--science-url",
        default="https://drive.google.com/file/d/1rZZX6_hg8WhCS3p8AfxMd0kPyXepvl8A/view?usp=sharing",
    )
    parser.add_argument(
        "--math-url",
        default="https://drive.google.com/file/d/1ywzofVptfkJtkdvsgQYyOfd2SwwMr9Sp/view?usp=sharing",
    )
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    downloads = [
        (args.grammar_url, out_dir / "peblo_pdf_grade4_english_grammar.pdf"),
        (args.science_url, out_dir / "peblo_pdf_grade3_science_plants_animals.pdf"),
        (args.math_url, out_dir / "peblo_pdf_grade1_math_numbers.pdf"),
    ]

    for url, path in downloads:
        print(f"Downloading {url} -> {path}")
        download_drive_file(url, path)
        if not path.exists() or path.stat().st_size < 1_000:
            raise RuntimeError(f"Download failed or file too small: {path}")
        try:
            reader = PdfReader(str(path))
            if len(reader.pages) < 1:
                raise RuntimeError("PDF has no pages")
            extracted = (reader.pages[0].extract_text() or "").strip()
            if len(extracted) < 50:
                raise RuntimeError("PDF text extraction too short")
        except Exception as exc:
            raise RuntimeError(f"Downloaded file does not look like a usable PDF: {path}") from exc

    print("Done.")


if __name__ == "__main__":
    main()

