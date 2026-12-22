#!/bin/sh
# Regenerates the light and dark SVG icons used by the README.
# Source glyphs come from Material Symbols Rounded (Apache-2.0).
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"

emit() {
  icon=$1
  shape=$2
  output=$3
  for mode in light dark; do
    node tools/make-feature-icon.mjs \
      "tools/readme-icons/$icon.svg" \
      "$shape" \
      "$mode" \
      "assets/readme/$output-$mode.svg" >/dev/null
  done
  echo "OK -> assets/readme/$output-{light,dark}.svg ($icon, $shape)"
}

emit cloud circle brand/logo
emit upload_file flower features/files
emit grid_view sunny features/browse
emit search circle features/find
emit play_circle cookie features/review
emit drive_file_move sunny features/organise
emit bar_chart flower features/manage
emit palette circle features/theme
emit terminal cookie features/cli
emit widgets flower sections/features
emit account_tree sunny sections/how-it-works
emit layers circle sections/stack
emit forum cookie sections/discord
emit rocket_launch flower sections/quick-start
emit tune sunny sections/configuration
emit terminal circle sections/cli
emit deployed_code cookie sections/docker
emit settings flower sections/systemd
emit api sunny sections/api
emit folder_open circle sections/layout
emit encrypted cookie sections/encryption
emit warning flower sections/limits
emit balance sunny sections/license
