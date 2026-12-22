#!/usr/bin/env bash
# install scribed into ~/.local/bin/scribed (and optionally ~/.config/scribed).
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${HOME}/.local/bin"
CFG_DIR="${HOME}/.config/scribed"

mkdir -p "$BIN_DIR" "$CFG_DIR"
chmod +x "$REPO_DIR/bin/scribed"
ln -sf "$REPO_DIR/bin/scribed" "$BIN_DIR/scribed"

if [ ! -f "$CFG_DIR/config.json" ]; then
  cat > "$CFG_DIR/config.json" <<EOF
{
  "ranker_model_path": "${REPO_DIR}/assets/ranker_model.json",
  "operator_profile_path": "${REPO_DIR}/assets/operator-profile.json",
  "voice_path": "${REPO_DIR}/assets/voice.md",
  "default_bar": 94,
  "default_floor": 85
}
EOF
  chmod 600 "$CFG_DIR/config.json"
  echo "Initialized ${CFG_DIR}/config.json (mode 0600)."
fi

"$BIN_DIR/scribed" doctor
