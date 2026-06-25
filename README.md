# Flashcards-Maker Usage Guide

A CLI tool that extracts text from PDF pages, feeds it to your local LLM (Ollama), generates active-recall flashcards, and **pushes them directly into Anki** via the AnkiConnect API. No `.apkg` files. No drag-and-drop import. Cards appear in Anki instantly.

---

## Table of Contents

1. [Quick Start](#quick-start)
2. [Full Installation](#full-installation)
3. [Prerequisites](#prerequisites)
4. [CLI Reference](#cli-reference)
5. [Page Numbering](#page-numbering)
6. [How the Pipeline Works](#how-the-pipeline-works)
7. [Workflow Examples](#workflow-examples)
8. [Generating Flashcards for a Whole Book](#generating-flashcards-for-a-whole-book)
9. [Choosing the Right Model](#choosing-the-right-model)
10. [Configuration](#configuration)
11. [Troubleshooting](#troubleshooting)

---

## Quick Start

```bash
# 1. Run the one-shot installer (handles everything)
chmod +x setup.sh && ./setup.sh

# 2. Start Anki, wait ~10 seconds for AnkiConnect to initialize

# 3. Generate flashcards from pages 5-20 of your PDF
flashcards your_book.pdf --start 5 --end 20 --deck "MyDeck"
```

That's it. Cards are pushed directly into Anki. Check Anki and you'll see them there.

---

## Full Installation

### Automated (Recommended)

```bash
# Clone the repo
git clone <repo-url> flashcards_maker && cd flashcards_maker

# Run the all-in-one installer
chmod +x setup.sh
./setup.sh
```

**What `setup.sh` installs** (idempotent — safe to re-run):

| Step | What it does |
|---|---|
| 1 | **Python 3.12** via deadsnakes PPA (if missing) |
| 2 | **uv** Python package manager |
| 3 | **Ollama** local LLM server |
| 4 | **AI model** (`qwen2.5-coder:32b` by default, pull if missing) |
| 5 | **Anki Desktop** (latest `.deb` from ankiweb.net) |
| 6 | **AnkiConnect add-on** (direct download into `addons21/`) |
| 7 | **Global `flashcards` command** via `uv tool install` |

### Manual Installation

If you prefer to install things yourself:

```bash
# 1. Python 3.12 + uv
sudo apt install python3.12 python3.12-venv python3.12-dev
curl -LsSf https://astral.sh/uv/install.sh | sh
source ~/.cargo/env

# 2. Ollama + AI model
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5-coder:32b

# 3. Anki + AnkiConnect
# Install Anki from https://apps.ankiweb.net/
# Then: Anki → Tools → Add-ons → Get Add-ons → 205470268

# 4. Flashcards CLI
cd flashcards_maker
uv tool install .
```

### Verify Installation

```bash
# Check the global command is available
which flashcards
flashcards --help

# Check Ollama is running
ollama list | grep qwen2.5-coder

# Check AnkiConnect is reachable
curl -s http://localhost:8765 -X POST -H "Content-Type: application/json" \
  -d '{"action":"version","version":6}' | python3 -m json.tool
```

---

## Prerequisites

| Requirement | Details |
|---|---|
| **Python 3.12+** | Installed via setup.sh or manually |
| **Ollama** | Must be serving locally (`http://localhost:11434`) |
| **Anki** | Desktop client, running with AnkiConnect add-on enabled |
| **AnkiConnect** | Add-on ID `205470268`, listening on `localhost:8765` |

### Start Ollama (if not already running)

```bash
ollama serve
```

Or run it as a background daemon:
```bash
nohup ollama serve &>/tmp/ollama.log &
```

### Start Anki

```bash
anki
```

Wait for Anki's main window to appear, then wait **~5-10 seconds** for the AnkiConnect add-on to initialize on port `8765`.

---

## CLI Reference

```
usage: flashcards [-h] --start START --end END [--deck DECK]
                  [--llm-url LLM_URL] [--model MODEL]
                  [--ankiconnect ANKICONNECT]
                  pdf_path
```

| Argument | Type | Required | Default | Description |
|---|---|---|---|---|
| `pdf_path` | positional | **yes** | — | Path to the input PDF file |
| `--start` | int | **yes** | — | First page to extract (0-indexed) |
| `--end` | int | **yes** | — | Last page to extract (0-indexed, inclusive) |
| `--deck` | str | no | `Flashcards` | Name of the Anki deck |
| `--llm-url` | str | no | `http://localhost:11434/api/chat` | Local LLM endpoint URL |
| `--model` | str | no | `qwen2.5-coder:32b` | Ollama model name to use |
| `--ankiconnect` | str | no | `http://localhost:8765` | AnkiConnect API URL override |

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
┌────────────────┐     ┌────────────────┐     ┌────────────────┐     ┌──────────────┐
│    Your PDF     │────▶│    PyMuPDF     │────▶│     Ollama     │────▶│  AnkiConnect │
│  (page range)   │     │   (extract     │     │   (generate    │     │   (push      │
│                 │     │    text)       │     │   flashcards)  │     │   cards)     │
└────────────────┘     └────────────────┘     └────────────────┘     └──────────────┘
                            │                       │                       │
                        Strips excessive         System prompt:          JSON-RPC call to
                        whitespace, merges       "Generate JSON         addNotes() → cards
                        paragraphs               with <question>,      appear instantly
                        Warns if >8000           <answer> objects"     in your Anki deck
                        words                    Code in <pre><code>,  (Uses standard
                        Regex fallback           Math in MathJax       "Basic" card model)
                        if JSON is wrapped
                        in conversational
                        filler
```

### Step 1 — PDF Extraction (PyMuPDF)

- Opens the PDF and extracts raw text from every page in the range
- Collapses triple+ newlines into double newlines
- Strips leading/trailing whitespace
- If extracted text exceeds **8,000 words**, prints a warning to stderr

### Step 2 — LLM Query (Ollama)

- Sends the cleaned text + system prompt to your local model
- System prompt (in `config.yaml`) instructs the model to output **strict JSON** with:
  - Question → Answer pairs
  - Code wrapped in `<pre><code class="language-...">` tags
  - Math in Anki MathJax delimiters: `\(` inline, `\[` block
- Regex fallback strips conversational filler if the model includes it

### Step 3 — Push to Anki (AnkiConnect)

- Checks that the target deck exists (creates it if not)
- Sends cards via the `addNotes()` JSON-RPC call
- Uses Anki's built-in **"Basic"** card model (Front = Question, Back = Answer)
- Cards appear **instantly** in Anki — no export, no import, no files

---

## Workflow Examples

### Example 1 — Quick Test

Generate flashcards from the first 5 pages:

```bash
flashcards automatetheboringstuffwithpython_new.pdf \
  --start 0 --end 4 \
  --deck "PythonAuto_Test"
```

Open Anki and check the "PythonAuto_Test" deck.

### Example 2 — Chapter Processing

```bash
flashcards automatetheboringstuffwithpython_new.pdf \
  --start 29 --end 44 \
  --deck "PythonAuto_Chapter4_Regex"
```

### Example 3 — Switch Models

Use a faster, lighter model for quick iteration:

```bash
flashcards some_tech_book.pdf \
  --start 0 --end 9 \
  --deck "QuickTest" \
  --model qwen2.5:14b
```

### Example 4 — Custom LLM Endpoint

If your LLM runs on a different port (e.g., LiteLLM proxy on port 4000):

```bash
flashcards notes.pdf \
  --start 0 --end 5 \
  --llm-url http://localhost:4000/v1/chat/completions \
  --model gpt-4o-mini
```

> **Note:** The tool auto-detects whether the URL is Ollama-style (`/api/chat`) or OpenAI-compatible (falls back to `choices[0].message.content` parsing).

### Example 5 — Remote AnkiConnect

If Anki runs on a different machine or uses a non-default port:

```bash
flashcards book.pdf --start 0 --end 5 \
  --ankiconnect http://192.168.1.100:8765 \
  --deck "RemoteDeck"
```

---

## Generating Flashcards for a Whole Book

Never feed an entire book in one go — it will overflow the context window and degrade output quality. Process chapter by chapter.

### Method: Batch Loop

```bash
#!/usr/bin/env bash
# generate_all.sh
set -euo pipefail

PDF="automatetheboringstuffwithpython_new.pdf"

# Process chapters in 20-page chunks
declare -A CHAPTERS=(
  ["Ch1_Install"]        = "0-19"
  ["Ch2_Basics"]         = "20-49"
  ["Ch3_IntroProg"]      = "50-59"
  ["Ch4_Regex"]          = "60-79"
  ["Ch5_FileIO"]         = "80-99"
  ["Ch6_Dictionaries"]   = "100-119"
  ["Ch7_StringFormats"]  = "120-139"
  ["Ch8_PatternMatch"]   = "140-159"
)

for name in "${!CHAPTERS[@]}"; do
  IFS=- read -r start end <<< "${CHAPTERS[$name]}"
  echo "=== Processing ${name} (pages ${start}-${end}) ==="
  flashcards "$PDF" \
    --start "$start" --end "$end" \
    --deck "PythonAutomate_${name}"
  sleep 2  # brief pause between API calls
  echo ""
done

echo "✅ All chapters pushed to Anki!"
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

## Choosing the Right Model

Your available Ollama models and their strengths:

| Model | Size | Best Use | Speed (est.) |
|---|---|---|---|
| `qwen2.5-coder:32b` | 32B params | **Code-heavy content** (default) | Medium |
| `qwen2.5:14b` | 14B params | Fast iteration, lighter content | Fast |
| `codestral:22b` | 22B params | Code + technical concepts | Medium-Fast |
| `llama3.1:8b` | 8B params | General textbook material | Fast |
| `mistral:7b` | 7B params | Quick drafts, very fast | Fastest |

### Quick Quality Test

Before processing a large chapter, test a single page:

```bash
flashcards book.pdf --start 5 --end 5 \
  --model qwen2.5:14b --deck "Test"
```

Open Anki and review the card quality. Once satisfied, scale up.

---

## Configuration

All settings live in [`config.yaml`](config.yaml):

```yaml
llm:
  url: "http://localhost:11434/api/chat"
  model: "qwen2.5-coder:32b"
  timeout: 600
  system_prompt: |
    You are an expert technical instructor. Read the provided text and
    generate active-recall flashcards...

pdf:
  max_words: 8000

anki:
  default_name: "Flashcards"
  ankiconnect_url: "http://localhost:8765"
```

Override anything via CLI flags (`--llm-url`, `--model`, `--deck`, `--ankiconnect`).

---

## Troubleshooting

### `ERROR: Cannot reach AnkiConnect at http://localhost:8765`

**Cause:** Anki isn't running or AnkiConnect hasn't initialized yet.

**Fix:**
```bash
# 1. Start Anki
anki

# 2. Wait ~10 seconds for AnkiConnect to start
# 3. Verify connectivity
curl -s http://localhost:8765 -X POST \
  -H "Content-Type: application/json" \
  -d '{"action":"version","version":6}' | python3 -m json.tool
```

### `ERROR: LLM request failed: 404 Client Error: Not Found`

**Cause:** Ollama isn't running, or the model name is wrong.

**Fix:**
```bash
# Start Ollama
ollama serve

# Verify the model exists (exact match)
ollama list

# Check it responds
curl -s http://localhost:11434/api/tags | python3 -m json.tool
```

### `ERROR: Could not extract valid JSON array from LLM response`

**Cause:** The model didn't produce valid JSON.

**Fix:**
- Increase page range (`--start 0 --end 5` instead of `--start 0 --end 0`)
- Switch to a stronger model (`--model qwen2.5-coder:32b`)
- Ensure the system prompt in `config.yaml` is properly formatted

### `WARNING: Extracted text is ~XXXX words (threshold 8000)`

**Cause:** Page range is too large and risks context-window overflow.

**Fix:** Split the range in half:
```bash
flashcards book.pdf --start 0 --end 24 --deck "Part1"
flashcards book.pdf --start 25 --end 50 --deck "Part2"
```

### PDF Extracts Nothing or Gibberish

**Cause:** The PDF is a scanned image, not text-based.

**Check:**
```bash
uv run python3 -c "
import fitz
d = fitz.open('book.pdf')
t = d[0].get_text()
print(f'Text on page 0: {len(t)} chars')
d.close()
"
```

**Fix:** If character count is near 0, use an OCR tool first:
```bash
# Install OCR tool
pip install pymupdf4llm
# or use Tesseract / any offline OCR to create a text-extractable PDF
```

### Timeout During LLM Query

**Cause:** Large prompts take longer. Default timeout is 10 min (600s).

**Fix:**
- Reduce page range
- Use a smaller model
- Edit `config.yaml` → increase `timeout:` value

### `ModuleNotFoundError`

**Cause:** Dependencies not installed in uv tool environment.

**Fix:**
```bash
cd flashcards_maker
uv tool install .
```

---

## File Structure

```
flashcards_maker/
├── deckbuilder.py       # Main CLI tool
├── config.yaml          # LLM, PDF, and AnkiConnect settings
├── setup.sh             # All-in-one installer
├── pyproject.toml       # Dependencies + entry-point
├── README.md
└── USAGE.md             # This file
```

---

## Notes

- **No `.apkg` files are generated.** Cards are pushed directly via AnkiConnect.
- **Anki must be running** and the AnkiConnect add-on (ID `205470268`) must be installed.
- The tool uses Anki's built-in **"Basic"** card model. Front = Question, Back = Answer.
- If a deck doesn't exist, it is auto-created by the tool.
- All cards are tagged with `ai_generated` for easy filtering in Anki.
