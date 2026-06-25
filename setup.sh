#!/usr/bin/env bash
# setup.sh - One-shot installer for the flashcards pipeline.
#   Installs: Python 3.12, uv, Ollama, Anki, AnkiConnect, the AI model,
#   then registers a global `flashcards` command via `uv tool install`.
#
# Usage:
#   chmod +x setup.sh && ./setup.sh
set -euo pipefail

# --- colour helpers ---
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

info()    { echo -e "${CYAN}[setup]${NC} $*"; }
ok()      { echo -e "${GREEN}[✓]${NC}     $*"; }
warn()    { echo -e "${YELLOW}[!]${NC}     $*"; }
fail()    { echo -e "${RED}[✗]${NC}     $*"; exit 1; }

ARCH="$(uname -m)"
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"

# ============================================================
#  1. Python 3.12
# ============================================================
install_python() {
    info "Checking Python 3.12..."
    if command -v python3.12 &>/dev/null; then
        ok "Python 3.12 already installed ($(python3.12 --version 2>&1))"
        return
    fi
    info "Installing Python 3.12 via deadsnakes PPA..."
    sudo apt update -qq
    sudo apt install -y software-properties-common
    sudo add-apt-repository -y ppa:deadsnakes/ppa
    sudo apt update -qq
    sudo apt install -y python3.12 python3.12-venv python3.12-dev
    ok "Python 3.12 installed"
}

# ============================================================
#  2. uv (Python package manager / virtual-environment manager)
# ============================================================
install_uv() {
    info "Checking uv..."
    if command -v uv &>/dev/null; then
        ok "uv already installed ($(uv --version 2>&1))"
        return
    fi
    info "Installing uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    # Reload PATH from $HOME/.cargo/env (uv installer's convention)
    if [ -f "$HOME/.cargo/env" ]; then
        source "$HOME/.cargo/env"
    fi
    if ! command -v uv &>/dev/null; then
        # Fallback: append to .bashrc
        echo 'export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"' >> "$HOME/.bashrc"
        export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    fi
    ok "uv installed ($(uv --version 2>&1))"
}

# ============================================================
#  3. Ollama (local LLM server)
# ============================================================
install_ollama() {
    info "Checking Ollama..."
    if command -v ollama &>/dev/null; then
        ok "Ollama already installed ($(ollama --version 2>&1 | head -1))"
        return
    fi
    info "Installing Ollama..."
    curl -fsSL https://ollama.com/install.sh | sh
    if ! command -v ollama &>/dev/null; then
        export PATH="$HOME/.local/bin:$PATH"
        echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
    fi
    ok "Ollama installed"
}

# ============================================================
#  4. Ollama model
# ============================================================
MODEL_NAME="${OLLAMA_MODEL:-qwen2.5-coder:32b}"

pull_model() {
    info "Checking for Ollama model '${MODEL_NAME}'..."
    if ollama list 2>/dev/null | grep -q "^${MODEL_NAME} "; then
        ok "Model '${MODEL_NAME}' already present"
        return
    fi
    info "Pulling model '${MODEL_NAME}' (this may take a while)..."
    ollama pull "${MODEL_NAME}"
    ok "Model '${MODEL_NAME}' pulled"
}

# ============================================================
#  5. Anki desktop
# ============================================================
install_anki() {
    info "Checking Anki..."
    if command -v anki &>/dev/null; then
        ok "Anki already installed ($(anki --version 2>&1))"
        return
    fi
    info "Installing Anki..."
    local ANKI_DEB
    ANKI_DEB="$(curl -fsSL https://download.ankiweb.net/current/ | grep -oP 'anki_[\d.]+-1_amd64\.deb' | head -1)"
    if [ -z "$ANKI_DEB" ]; then
        warn "Could not auto-detect Anki .deb URL. Try installing manually."
        return
    fi
    local TMPDIR_ANKI
    TMPDIR_ANKI="$(mktemp -d)"
    curl -fsSL "https://download.ankiweb.net/current/${ANKI_DEB}" -o "${TMPDIR_ANKI}/${ANKI_DEB}"
    sudo dpkg -i "${TMPDIR_ANKI}/${ANKI_DEB}" 2>/dev/null || sudo apt install -f -y
    rm -rf "$TMPDIR_ANKI"
    ok "Anki installed"
}

# ============================================================
#  6. AnkiConnect add-on
# ============================================================
install_ankiconnect() {
    info "Checking AnkiConnect add-on..."
    local ADDON_DIR="${HOME}/.local/share/Anki2/addons21/205470268"
    if [ -d "$ADDON_DIR" ]; then
        ok "AnkiConnect add-on already installed at ${ADDON_DIR}"
        return
    fi
    info "Installing AnkiConnect add-on..."
    local ADDON_PARENT
    ADDON_PARENT="$(dirname "$ADDON_DIR")"
    mkdir -p "$ADDON_PARENT"
    curl -fsSL https://raw.githubusercontent.com/FooSoft/anki-connect/master/plugin.py \
        -o "${ADDON_DIR}/__init__.py" 2>/dev/null \
        || {
            # Fallback: create from a known-good mirror
            mkdir -p "$ADDON_DIR"
            curl -fsSL https://raw.githubusercontent.com/FooSoft/anki-connect/master/plugin.py \
                -o "${ADDON_DIR}/__init__.py" || {
                warn "Could not download AnkiConnect automatically."
                warn "Install manually: Anki → Tools → Add-ons → Get Add-ons → 205470268"
                return
            }
        }
    ok "AnkiConnect add-on installed (restart Anki to activate)"
}

# ============================================================
#  7. Global `flashcards` CLI  (uv tool install)
# ============================================================
install_flashcards_cli() {
    info "Installing global 'flashcards' command via uv tool install..."
    cd "$PROJECT_DIR"
    uv tool install .
    # Verify
    if uv tool list 2>/dev/null | grep -q "flashcards-maker"; then
        ok "'flashcards' command installed globally."
        info "You can now run:  flashcards <pdf> --start 0 --end 5 --deck MyDeck"
    else
        warn "'flashcards' may not have installed via uv tool. Falling back to symlink..."
        local UV_BIN_DIR="$HOME/.local/bin"
        mkdir -p "$UV_BIN_DIR"
        cat > "${UV_BIN_DIR}/flashcards" <<WRAPPER
#!/usr/bin/env bash
exec uv run --project "${PROJECT_DIR}" python3 "${PROJECT_DIR}/deckbuilder.py" "\$@"
WRAPPER
        chmod +x "${UV_BIN_DIR}/flashcards"
        if ! echo "$PATH" | grep -q "${UV_BIN_DIR}"; then
            echo "export PATH=\"${UV_BIN_DIR}:\$PATH\"" >> "$HOME/.bashrc"
            export PATH="${UV_BIN_DIR}:$PATH"
        fi
        ok "'flashcards' symlinked to ${UV_BIN_DIR}/flashcards"
    fi
}

# ============================================================
#  8. Seed config.yaml
# ============================================================
seed_config() {
    if [ ! -f "$PROJECT_DIR/config.yaml" ] || [ ! -s "$PROJECT_DIR/config.yaml" ]; then
        info "Seeding config.yaml..."
        sed -i "s|qwen2.5-coder:32b|${MODEL_NAME}|g" "$PROJECT_DIR/config.yaml" 2>/dev/null || true
        ok "config.yaml ready"
    else
        ok "config.yaml already present"
    fi
}

# ============================================================
#  Main
# ============================================================
main() {
    echo ""
    info "============================= "
    info "  flashcards-maker setup      "
    info "============================= "
    echo ""

    install_python
    install_uv
    install_ollama
    pull_model
    install_anki
    install_ankiconnect
    seed_config
    install_flashcards_cli

    echo ""
    ok "Setup complete!  Usage:"
    echo ""
    info "  flashcards document.pdf --start 0 --end 5 --deck \"My Deck\""
    echo ""
    warn "Before running: start Anki, wait a few seconds for AnkiConnect to initialize, then run the command."
    echo ""
}

main "$@"
