#!/bin/bash
# Prepare a synthetic, reconciled GnuCash book for manual issue #15 GUI verification.
# This script creates setup data only; it does not change application behavior.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

scratch="${GNUCASH_VALIDATION_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/gnucash-importer/t064}"
export GNUCASH_VALIDATION_DIR="${scratch}"
mkdir -p "${scratch}"

book="${scratch}/plain-reconciled-book.gnucash"
export_file="${scratch}/loan.csv"

cat >"${export_file}" <<'CSV'
Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial
000999000111,10/11/2026,Payment,50.00,,-50.00,,SER1
CSV

PYTHONPATH=tests poetry run python - <<'PY'
from pathlib import Path
from fixtures.parser_book import write_book

import os

write_book(
    Path(os.environ["GNUCASH_VALIDATION_DIR"]) / "plain-reconciled-book.gnucash",
    gzip=False,
)
PY

poetry run gnucash-importer import "${export_file}" \
    --book "${book}" --apply
poetry run gnucash-importer reconcile "${export_file}" \
    --book "${book}" --apply

if ! command -v gnucash >/dev/null || ! command -v Xvfb >/dev/null || ! command -v xdotool >/dev/null; then
    cat >&2 <<'MSG'
Missing GUI prerequisites.
Install them on Debian/Ubuntu with:
  sudo apt-get install gnucash xvfb xdotool python3-gi gir1.2-gtk-3.0 dbus-x11 imagemagick
Then rerun this script.
MSG
    exit 2
fi

display=:99
Xvfb "${display}" -screen 0 1600x1000x24 -nolisten tcp &
xvfb_pid=$!
trap 'kill "${xvfb_pid}" 2>/dev/null || true' EXIT
sleep 2

export DISPLAY="${display}"
export GNOME_BACKEND=x11
export HOME="${scratch}/home"
mkdir -p "${HOME}"

echo
echo "Synthetic reconciled book: ${book}"
echo "In GnuCash:"
echo "1. Open Liabilities > Home Loan."
echo "2. Open Actions > Reconcile Account."
echo "3. Record the Reconcile window's Starting Balance."
echo "4. Confirm the Payment split is reconciled and compare its starting balance"
echo "   with the fixture's pre-transaction opening balance (0.00)."
echo

dbus-run-session -- gnucash "${book}"
