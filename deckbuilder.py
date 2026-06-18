#!/usr/bin/env python3
"""
deckbuilder.py - PDF-to-Anki flashcard pipeline using a local LLM.

Usage:
    python deckbuilder.py <pdf_path> --start <start_page> --end <end_page> \
        --deck <deck_name> --out <output.apkg>

Configuration is loaded from config.yaml (same directory as this script).
    CLI flags override config values.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

import fitz
import genanki
import requests
import yaml

# ---------------------------------------------------------------------------
# Config loader
# ---------------------------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
CONFIG_PATH = SCRIPT_DIR / "config.yaml"


def load_config() -> dict:
    """Load config.yaml; return fallback defaults if file is missing."""
    fallback = {
        "llm": {
            "url": "http://localhost:11434/api/chat",
            "model": "qwen2.5-coder:32b",
            "timeout": 600,
            "system_prompt": (
                "You are an expert technical instructor. Read the provided text and "
                "generate active-recall flashcards. Extract only the most crucial "
                "architectural concepts, syntax, and mechanics.\n"
                "Output strict JSON only: An array of objects with 'question' and "
                "'answer' keys.\n"
                'Code formatting: Wrap all code snippets in <pre><code class="language-name">...</code></pre>. '
                "You MUST HTML-escape angle brackets inside code (e.g., use &lt; and &gt;).\n"
                "Math formatting: Use Anki's native MathJax delimiters: \\\\( for inline "
                "math and \\\\[ for block math. Do NOT use standard markdown dollar signs."
            ),
        },
        "pdf": {"max_words": 8000},
        "anki": {
            "default_name": "Flashcards",
            "default_output": "output.apkg",
            "highlightjs_version": "11.9.0",
        },
    }
    if CONFIG_PATH.is_file():
        try:
            with open(CONFIG_PATH) as f:
                data = yaml.safe_load(f) or {}
            for section in fallback:
                if section in data:
                    fallback[section].update(data[section])
            return fallback
        except Exception as exc:
            print(f"WARNING: Failed to parse {CONFIG_PATH}: {exc}", file=sys.stderr)
    return fallback


CFG = load_config()

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _dedup_id(name: str) -> int:
    """Return a deterministic positive int derived from *name* for genanki IDs."""
    return int(hashlib.sha256(name.encode()).hexdigest()[:8], 16) % (2**31)


def extract_text(pdf_path: str, start: int, end: int) -> str:
    """Extract and clean text from *pdf_path* pages [*start*, *end*] (0-based)."""
    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        print(f"ERROR: Cannot open PDF: {exc}", file=sys.stderr)
        sys.exit(1)

    pages = list(range(start, min(end + 1, len(doc))))
    if not pages:
        print("ERROR: No pages to extract.  Check --start / --end values.", file=sys.stderr)
        sys.exit(1)

    raw: list[str] = []
    for p_idx in pages:
        text = doc[p_idx].get_text()
        raw.append(text)

    doc.close()

    combined = "\n".join(raw)
    combined = re.sub(r"\n{3,}", "\n\n", combined.strip())

    max_words = CFG["pdf"]["max_words"]
    word_count = len(combined.split())
    if word_count > max_words:
        print(
            f"WARNING: Extracted text is ~{word_count} words "
            f"(threshold {max_words}).  Context-window overflow "
            "may degrade output quality.  Consider a narrower page range.",
            file=sys.stderr,
        )

    return combined


def query_llm(text: str, url: str, model: str, timeout: int, system_prompt: str) -> list[dict]:
    """Send *text* to the local LLM and return parsed flashcard dicts."""
    parsed_url = urlparse(url)
    is_ollama_chat = parsed_url.path.endswith("/api/chat")

    if is_ollama_chat:
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text},
            ],
            "stream": False,
        }
    else:
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text},
            ],
        }

    try:
        resp = requests.post(url, json=payload, timeout=timeout)
        resp.raise_for_status()
    except requests.RequestException as exc:
        print(f"ERROR: LLM request failed: {exc}", file=sys.stderr)
        sys.exit(1)

    body = resp.json()

    if is_ollama_chat:
        raw = body.get("message", {}).get("content", "")
    else:
        raw = body.get("choices", [{}])[0].get("message", {}).get("content", "")

    return _parse_json(raw)


def _parse_json(raw: str) -> list[dict]:
    """Best-effort JSON array extraction with regex fallback."""
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return data
    except json.JSONDecodeError:
        pass

    match = re.search(r"\[.*\]", raw, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group())
            if isinstance(data, list):
                return data
        except json.JSONDecodeError:
            pass

    print(
        "ERROR: Could not extract valid JSON array from LLM response.",
        file=sys.stderr,
    )
    sys.exit(1)

# ---------------------------------------------------------------------------
# Anki build
# ---------------------------------------------------------------------------

def build_deck(cards: list[dict], deck_name: str, out_path: str) -> None:
    """Generate an Anki .apkg package from *cards*."""
    model_id = _dedup_id(deck_name)
    deck_id = _dedup_id(f"deck-{deck_name}")

    hljs_ver = CFG["anki"]["highlightjs_version"]

    model = genanki.Model(
        model_id,
        deck_name.upper(),
        fields=[
            {"name": "Question"},
            {"name": "Answer"},
        ],
        templates=[
            {
                "name": "Card 1",
                "qfmt": "{{Question}}",
                "afmt": (
                    '<div id="anki-card">'
                    "{{FrontSide}}"
                    "<hr id='answer'>"
                    "{{Answer}}"
                    "</div>"
                    f"<script src='https://cdnjs.cloudflare.com/ajax/libs/"
                    f"highlight.js/{hljs_ver}/highlight.min.js'></script>"
                    "<script>"
                    "document.querySelectorAll('pre code').forEach(function(block){"
                    "hljs.highlightElement(block);});"
                    "</script>"
                ),
            },
        ],
    )

    deck = genanki.Deck(deck_id, deck_name)

    for card in cards:
        question = card.get("question", "")
        answer = card.get("answer", "")
        note = genanki.Note(model=model, fields=[question, answer])
        deck.add_note(note)

    package = genanki.Package(deck)
    package.write_to_file(out_path)
    print(f"SUCCESS: Deck written to {out_path}  ({len(cards)} cards)")

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    cfg_llm = CFG["llm"]
    cfg_anki = CFG["anki"]

    parser = argparse.ArgumentParser(
        description="Extract text from a PDF, generate flashcards via a "
        "local LLM, and compile an Anki .apkg deck.",
    )
    parser.add_argument(
        "pdf_path",
        help="Path to the input PDF file.",
    )
    parser.add_argument(
        "--start",
        type=int,
        required=True,
        help="First page number (0-based).",
    )
    parser.add_argument(
        "--end",
        type=int,
        required=True,
        help="Last page number inclusive (0-based).",
    )
    parser.add_argument(
        "--deck",
        default=cfg_anki["default_name"],
        help=f"Name of the Anki deck (default: {cfg_anki['default_name']}).",
    )
    parser.add_argument(
        "--out",
        default=cfg_anki["default_output"],
        help=f"Output .apkg file path (default: {cfg_anki['default_output']}).",
    )
    parser.add_argument(
        "--llm-url",
        default=cfg_llm["url"],
        help=f"URL of the local LLM endpoint (default: {cfg_llm['url']}).",
    )
    parser.add_argument(
        "--model",
        default=cfg_llm["model"],
        help=f"Ollama model name (default: {cfg_llm['model']}).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.start < 0 or args.end < 0 or args.end < args.start:
        print("ERROR: --start must be <= --end and both must be >= 0.", file=sys.stderr)
        sys.exit(1)

    cfg_llm = CFG["llm"]

    out_path = Path(args.out)
    if out_path.is_dir() or out_path.suffix != ".apkg":
        out_path = out_path.with_suffix("")
        out_path = SCRIPT_DIR / "decks" / f"{args.deck.replace(' ', '_')}.apkg"
    if not out_path.is_absolute():
        out_path = SCRIPT_DIR / "decks" / out_path.name

    out_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Output folder: {out_path.parent.resolve()}")

    print(f"Extracting text from {args.pdf_path} (pages {args.start}-{args.end})...")
    text = extract_text(args.pdf_path, args.start, args.end)
    print(f"  -> {len(text)} characters extracted.")

    print(f"Querying local LLM at {args.llm_url} (model: {args.model}) ...")
    cards = query_llm(
        text,
        url=args.llm_url,
        model=args.model,
        timeout=cfg_llm["timeout"],
        system_prompt=cfg_llm["system_prompt"],
    )
    print(f"  -> {len(cards)} flashcards received.")

    print("Building Anki package ...")
    build_deck(cards, args.deck, str(out_path))


if __name__ == "__main__":
    main()
