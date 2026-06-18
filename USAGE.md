# Deckbuilder Usage Guide

A CLI tool that extracts text from PDF pages, feeds it to your local LLM (Ollama), generates active-recall flashcards, and compiles them into an Anki `.apkg` deck with syntax highlighting and MathJax support.

---

## Table of Contents

1. [Quick Start](#quick-start)
2. [Prerequisites](#prerequisites)
3. [CLI Reference](#cli-reference)
4. [Page Numbering](#page-numbering)
5. [How the Pipeline Works](#how-the-pipeline-works)
6. [Workflow Examples](#workflow-examples)
7. [Generating Flashcards for a Whole Book](#generating-flashcards-for-a-whole-book)
8. [Importing into Anki](#importing-into-anki)
9. [Choosing the Right Model](#choosing-the-right-model)
10. [Troubleshooting](#troubleshooting)

---

## Quick Start

```bash
# 1. Make sure Ollama is running
ollama serve

# 2. Run deckbuilder on pages 5-20 of your PDF
uv run python3 deckbuilder.py your_book.pdf \
  --start 5 --end 20 \
  --deck "MyDeck" \
  --out my_flashcards.apkg
```

Drag `my_flashcards.apkg` into Anki and you're done.

---

## Prerequisites

| Requirement | Details |
|---|---|
| **Python 3.12+** | Managed via `.python-version` in this repo |
| **Ollama** | Must be running locally (`http://localhost:11434`) |
| **Dependencies** | Install with `uv sync` |

**Install dependencies:**

```bash
uv sync
```

**Check that Ollama is running:**

```bash
curl -s http://localhost:11434/api/tags | python3 -m json.tool | head -20
```

**Pull a model (if you haven't already):**

```bash
ollama pull qwen2.5-coder:32b
```

---

## CLI Reference

```
usage: deckbuilder.py [-h] --start START --end END [--deck DECK]
                      [--out OUT] [--llm-url LLM_URL] [--model MODEL]
                      pdf_path
```

| Argument | Type | Required | Default | Description |
|---|---|---|---|---|
| `pdf_path` | positional | yes | — | Path to the input PDF file |
| `--start` | int | yes | — | First page to extract (0-indexed) |
| `--end` | int | yes | — | Last page to extract (0-indexed, inclusive) |
| `--deck` | str | no | `Flashcards` | Name of the Anki deck |
| `--out` | str | no | `output.apkg` | Output `.apkg` file path |
| `--llm-url` | str | no | `http://localhost:11434/api/chat` | Local LLM endpoint URL |
| `--model` | str | no | `qwen2.5-coder:32b` | Ollama model name to use |

---

## Page Numbering

Pages are **0-indexed** — meaning page `0` is the first page of the PDF.

| You want… | `--start` | `--end` |
|---|---|---|
| Only the first page | `0` | `0` |
| Pages 1-5 | `0` | `4` |
| Pages 10-15 | `9` | `14` |
| First 20 pages | `0` | `19` |

> **Tip:** To find how many pages your PDF has:
> ```bash
> uv run python3 -c "import fitz; d=fitz.open('book.pdf'); print(f'{len(d)} pages'); d.close()"
> ```

---

## How the Pipeline Works

```
┌─────────────┐     ┌──────────────┐     ┌─────────────┐     ┌──────────┐
│   Your PDF   │────▶│  PyMuPDF     │────▶│  Ollama     │────▶│   genanki│──▶ .apkg
│  (page range)│     │  (extract    │     │  (generate   │     │  (build  │
│             │     │   text)       │     │   flashcards)│     │   deck)  │
└─────────────┘     └──────────────┘     └─────────────┘     └──────────┘
                         │                    │                    │
                     Strips excessive      System prompt:       Question front
                     whitespace, merges    "Generate JSON       + Answer back,
                     paragraphs            with <question>,     highlight.js,
                     Warns if >8000        <answer> objects"    MathJax support
                     words
                     Regex fallback
                     if JSON is wrapped
                     in conversational
                     filler
```

### Step 1 — PDF Extraction (PyMuPDF)

- Opens the PDF and extracts raw text from every page in the range
- Collapses triple+ newlines into double newlines
- Strips leading/trailing whitespace
- If extracted text exceeds **8,000 words**, prints a warning to stderr

### Step 2 — LLM Query (Ollama / OpenAI Compatible)

- Sends the cleaned text + system prompt to your local model
- System prompt instructs the model to output **strict JSON** with:
  - Code wrapped in `<pre><code class="...">` tags (HTML-escaped brackets)
  - Math in Anki MathJax delimiters: `\(` inline, `\[` block
- Regex fallback (`\[.*\]`) strips conversational filler if the model includes it

### Step 3 — Anki Package Generation (genanki)

- Creates a deterministic `model_id` and `deck_id` from the deck name (SHA-256 hash)
- Each card front shows the question
- Each card back shows the question, a divider, the answer, plus injected `<script>` tags for **highlight.js** syntax highlighting
- Exports a valid `.apkg` file importable by Anki Desktop or Mobile

---

## Workflow Examples

### Example 1 — Single Chapter

Generate flashcards from pages 30-45 of your book:

```bash
uv run python3 deckbuilder.py automatetheboringstuffwithpython_new.pdf \
  --start 29 --end 44 \
  --deck "PythonAutomate_Regex" \
  --out decks/chapter4_regex.apkg
```

### Example 2 — Switch Models

Use a faster, lighter model for quick iteration:

```bash
uv run python3 deckbuilder.py some_tech_book.pdf \
  --start 0 --end 9 \
  --deck "QuickTest" \
  --model qwen3.6:14b \
  --out quick_test.apkg
```

### Example 3 — Custom LLM Endpoint

If your LLM runs on a different port (e.g., LiteLLM proxy on port 4000):

```bash
uv run python3 deckbuilder.py notes.pdf \
  --start 0 --end 5 \
  --llm-url http://localhost:4000/v1/chat/completions \
  --model gpt-4o-mini \
  --out proxied.apkg
```

> **Note:** The tool auto-detects whether the URL is Ollama-style (`/api/chat`) or OpenAI-compatible (falls back to `choices[0].message.content` parsing).

---

## Generating Flashcards for a Whole Book

Never feed an entire book in one go — it will overflow the context window and degrade output quality. Process chapter by chapter.

### Method: Manual Page Ranges

```bash
mkdir -p decks

# Chapter 1
uv run python3 deckbuilder.py book.pdf --start 0   --end 19  --deck "Book_Ch1" --out decks/ch1.apkg

# Chapter 2
uv run python3 deckbuilder.py book.pdf --start 20  --end 49  --deck "Book_Ch2" --out decks/ch2.apkg

# Chapter 3
uv run python3 deckbuilder.py book.pdf --start 50  --end 89  --deck "Book_Ch3" --out decks/ch3.apkg

# ... and so on
```

### Method: Batch Script

Create `generate_all.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail

PDF="automatetheboringstuffwithpython_new.pdf"
BASE="decks"
mkdir -p "$BASE"

declare -A CHAPTERS=(
  ["Chapter_1"]= "0-19"
  ["Chapter_2"]= "20-49"
  ["Chapter_3"]= "50-59"
  ["Chapter_4"]= "60-79"
  ["Chapter_5"]= "80-99"
  ["Chapter_6"]= "100-119"
  ["Chapter_7"]= "120-139"
  ["Chapter_8"]= "140-159"
  ["Chapter_9"]= "160-179"
  ["Chapter_10"]= "180-199"
  ["Chapter_11"]= "200-219"
  ["Chapter_12"]= "220-239"
  ["Chapter_13"]= "240-259"
  ["Chapter_14"]= "260-279"
  ["Chapter_15"]= "280-299"
  ["Chapter_16"]= "300-319"
)

for name in "${!CHAPTERS[@]}"; do
  IFS=- read -r start end <<< "${CHAPTERS[$name]}"
  echo "=== Processing $name (pages $start-$end) ==="
  uv run python3 deckbuilder.py "$PDF" \
    --start "$start" --end "$end" \
    --deck "PythonAutomate_${name}" \
    --out "${BASE}/${name}.apkg"
  echo ""
done

echo "All chapters done. Output in $BASE/"
```

```bash
chmod +x generate_all.sh
./generate_all.sh
```

### Recommended Chunk Sizes

| Content density | Pages per chunk | Why |
|---|---|---|
| Light (text-heavy) | 10-20 | Low word count per page |
| Medium (mix of text + code) | 8-12 | Code adds token weight |
| Dense (code + diagrams) | 5-8 | High information density |

> If you see the `WARNING: Extracted text is ~XXXX words (threshold 8000)` message, split your range in half.

---

## Importing into Anki

### Anki Desktop

1. Open Anki
2. Drag the `.apkg` file onto the Anki window, **or**
3. File → Import → select the `.apkg` file

### AnkiMobile (iOS)

1. Email or AirDrop the `.apkg` to your device
2. Open it — AnkiMobile will handle the import automatically

### AnkiDroid (Android)

1. Place `.apkg` in your card folder or share it
2. Tap the file → AnkiDroid opens and imports

### Duplicate Handling

Each deck name generates a deterministic `deck_id` from its SHA-256 hash. This means:

- Re-running the same command with the same `--deck` name produces the **same deck ID**
- Anki will show an option to **import new** and **update existing** cards when you re-import
- Change the `--deck` name to force a brand-new deck

---

## Choosing the Right Model

Your available Ollama models and their strengths:

| Model | Size | Best Use | Speed (est.) |
|---|---|---|---|
| `qwen2.5-coder:32b` | 32B params | **Code-heavy content** (default) | Medium |
| `qwen3.6:14b` | 14B params | Fast iteration, lighter content | Fast |
| `codestral:22b` | 22B params | Code + technical concepts | Medium-Fast |
| `qwen2.5:14b` | 14B params | General textbook material | Fast |
| `qwen3.6:27b-q4_K_M` | 27B params | Complex, multi-topic | Medium |
| `gemma4:26b-a4b-it-q4_K_M` | 26B params | Alternative general-purpose | Medium |

### Quick Quality Test

Before processing a large chapter, test a single page:

```bash
uv run python3 deckbuilder.py book.pdf --start 5 --end 5 \
  --model qwen3.6:14b --deck "Test" --out /tmp/test.apkg
```

Open `/tmp/test.apkg` in Anki and review the card quality. Once satisfied, scale up.

---

## Troubleshooting

### `ERROR: LLM request failed: 404 Client Error: Not Found`

Ollama isn't running or returned empty. Fix:

```bash
# Start Ollama
ollama serve

# Verify it responds
curl -s http://localhost:11434/api/tags

# Make sure your model name matches exactly (check quotes and case)
ollama list
```

### `ERROR: Could not extract valid JSON array from LLM response`

The model didn't produce valid JSON. This happens with very small inputs or weak models. Fix:

- Increase page range (`--start 0 --end 5` instead of `0 --end 0`)
- Switch to a stronger model (`--model qwen2.5-coder:32b`)

### `WARNING: Extracted text is ~XXXX words (threshold 8000)`

Your page range is too large. Split it:

```bash
# Instead of: --start 0 --end 50
# Do:
--start 0 --end 24
--start 25 --end 50
```

### PDF Extracts Nothing or Gibberish

Some PDFs are scanned images. Check:

```bash
uv run python3 -c "
import fitz
d = fitz.open('book.pdf')
t = d[0].get_text()
print(f'Text on page 0: {len(t)} chars')
d.close()
"
```

If character count is near 0, the PDF is scanned — you'll need OCR first:

```bash
pip install pymupdf4llm
# or use any OCR tool (Tesseract, etc.) to create a text-extractable PDF
```

### Cards Look Unstyled in Anki

The highlight.js script loads from a CDN. Make sure Anki has internet access. The back template includes:

```html
<script src='https://cdnjs.cloudflare.com/ajax/libs/highlight.js/11.9.0/highlight.min.js'></script>
```

### Timeout During LLM Query

Large page ranges produce large prompts that take longer to process. The default timeout is 10 minutes (600s). If you still hit it:

- Reduce page range
- Use a smaller model
- Edit `deckbuilder.py` line 110 to increase `timeout=`

### Missing Module Errors

If you see `ModuleNotFoundError`, dependencies aren't installed in the active environment:

```bash
uv sync
# Then always run with:
uv run python3 deckbuilder.py ...
```

---

## File Structure

```
flashcards_maker/
├── deckbuilder.py      # Main tool (267 lines)
├── pyproject.toml      # Dependencies + metadata
├── .python-version     # Python 3.12
├── README.md
└── USAGE.md            # This file
```

## License

Built with Python 3, PyMuPDF, requests, and genanki.
