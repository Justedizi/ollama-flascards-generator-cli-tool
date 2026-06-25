#!/usr/bin/env python3
"""
deckbuilder.py - PDF-to-Anki flashcard pipeline using a local LLM + AnkiConnect.

Usage:
    python deckbuilder.py <pdf_path> --start <start_page> --end <end_page> \
        --deck <deck_name>

Configuration is loaded from config.yaml (same directory as this script).
    CLI flags override config values.

Flashcards are pushed directly into your running Anki instance via AnkiConnect
    (default: http://localhost:8765). No .apkg files are generated.
"""

import argparse
import json
import os
import re
import sys
from urllib.parse import urlparse

import fitz
import requests
import yaml

# ---------------------------------------------------------------------------
# Config loader
# ---------------------------------------------------------------------------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "."
CONFIG_PATH = os.path.join(SCRIPT_DIR, "config.yaml")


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
            "ankiconnect_url": "http://localhost:8765",
        },
    }
    try:
        with open(CONFIG_PATH) as f:
            data = yaml.safe_load(f) or {}
        for section in fallback:
            if section in data:
                fallback[section].update(data[section])
    except FileNotFoundError:
        pass
    except Exception as exc:
        print(f"WARNING: Failed to parse {CONFIG_PATH}: {exc}", file=sys.stderr)
    return fallback


CFG = load_config()

# ---------------------------------------------------------------------------
# AnkiConnect helpers
# ---------------------------------------------------------------------------
ANKICONNECT_URL = CFG["anki"].get("ankiconnect_url", "http://localhost:8765")
ANKICONNECT_VERSION = 6


def _anki_connect(action: str, params: dict = None) -> dict:
    """Send a JSON-RPC call to AnkiConnect and return the result body."""
    payload = {
        "action": action,
        "version": ANKICONNECT_VERSION,
    }
    if params is not None:
        payload["params"] = params
    try:
        resp = requests.post(ANKICONNECT_URL, json=payload, timeout=10)
        resp.raise_for_status()
    except requests.ConnectionError:
        print(
            f"ERROR: Cannot reach AnkiConnect at {ANKICONNECT_URL}.\n"
            "  Make sure Anki is running with the AnkiConnect add-on enabled.",
            file=sys.stderr,
        )
        sys.exit(1)
    except requests.RequestException as exc:
        print(f"ERROR: AnkiConnect request failed: {exc}", file=sys.stderr)
        sys.exit(1)

    body = resp.json()
    if "error" in body and body["error"] is not None:
        print(f"ERROR: AnkiConnect returned an error: {body['error']}", file=sys.stderr)
        sys.exit(1)
    return body.get("result", {})


def ensure_deck(deck_name: str) -> None:
    """Create the deck in Anki if it doesn't already exist."""
    try:
        _anki_connect("deckNames")
    except SystemExit:
        raise
    try:
        decks = _anki_connect("deckNames")
        if deck_name not in decks:
            _anki_connect("createDeck", {"deck": deck_name})
            print(f"  -> Created new deck '{deck_name}' in Anki.")
        else:
            print(f"  -> Deck '{deck_name}' already exists in Anki.")
    except Exception as exc:
        print(f"WARNING: Could not verify deck existence: {exc}", file=sys.stderr)


def push_cards_to_anki(cards: list[dict], deck_name: str) -> None:
    """Push flashcards into Anki via AnkiConnect using the standard 'Basic' model."""
    notes = [
        {
            "deckName": deck_name,
            "modelName": "Basic",
            "fields": {
                "Front": card.get("question", ""),
                "Back": card.get("answer", ""),
            },
            "tags": ["ai_generated"],
        }
        for card in cards
    ]
    if not notes:
        print("WARNING: No cards to push to Anki.", file=sys.stderr)
        return

    try:
        result = _anki_connect("addNotes", {"notes": notes})
        added = result.get("note", 0) if isinstance(result, dict) else len(result)
        print(f"  -> Successfully pushed {added} cards to Anki deck '{deck_name}'.")
    except SystemExit:
        raise
    except Exception as exc:
        print(f"ERROR: Failed to push cards to Anki: {exc}", file=sys.stderr)
        sys.exit(1)

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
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
# CLI
# ---------------------------------------------------------------------------
def parse_args() -> argparse.Namespace:
    cfg_llm = CFG["llm"]
    cfg_anki = CFG["anki"]

    parser = argparse.ArgumentParser(
        description="Extract text from a PDF, generate flashcards via a "
        "local LLM, and push flashcards directly into Anki via AnkiConnect.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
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
        "--llm-url",
        default=cfg_llm["url"],
        help=f"URL of the local LLM endpoint (default: {cfg_llm['url']}).",
    )
    parser.add_argument(
        "--model",
        default=cfg_llm["model"],
        help=f"Ollama model name (default: {cfg_llm['model']}).",
    )
    parser.add_argument(
        "--ankiconnect",
        default=None,
        help="Override AnkiConnect URL (default: from config.yaml).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.start < 0 or args.end < 0 or args.end < args.start:
        print("ERROR: --start must be <= --end and both must be >= 0.", file=sys.stderr)
        sys.exit(1)

    cfg_llm = CFG["llm"]

    # Resolve AnkiConnect URL (CLI override -> config -> default)
    global ANKICONNECT_URL
    ANKICONNECT_URL = args.ankiconnect or CFG["anki"].get(
        "ankiconnect_url", "http://localhost:8765"
    )

    print(f"AnkiConnect endpoint: {ANKICONNECT_URL}")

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

    print("Pushing flashcards into Anki ...")
    ensure_deck(args.deck)
    push_cards_to_anki(cards, args.deck)
    print("SUCCESS: Flashcards pushed directly into Anki.")


if __name__ == "__main__":
    main()
