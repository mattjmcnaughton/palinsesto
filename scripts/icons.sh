#!/usr/bin/env bash
# Redraw the PNG and ICO icons from public/icon.svg and public/favicon.svg.
# Needs agent-browser (Chrome renders the SVGs) and ImageMagick.
set -euo pipefail
public="$(cd "$(dirname "$0")/../src/palinsesto/web/frontend/public" && pwd)"
tmp="$(mktemp -d)"
shot() { # shot <svg> <pixels> <png>
  printf '<body style="margin:0"><img src="file://%s" width="%s" height="%s" style="display:block">' "$1" "$2" "$2" >"$tmp/page.html"
  agent-browser open "file://$tmp/page.html" >/dev/null
  agent-browser set viewport "$2" "$2" 1 >/dev/null
  agent-browser screenshot "$3" >/dev/null
}
shot "$public/icon.svg" 512 "$public/icon-512.png"
magick "$public/icon-512.png" -resize 192x192 "$public/icon-192.png"
magick "$public/icon-512.png" -resize 180x180 "$public/apple-touch-icon.png"
# The favicon's corners are transparent, so render it on a page with no background.
printf '<html style="background:transparent"><body style="margin:0"><img src="file://%s" width="256" height="256" style="display:block">' "$public/favicon.svg" >"$tmp/page.html"
agent-browser open "file://$tmp/page.html" >/dev/null
agent-browser set viewport 256 256 1 >/dev/null
agent-browser screenshot "$tmp/favicon.png" >/dev/null
magick "$tmp/favicon.png" -fuzz 2% -fill none -draw 'color 0,0 floodfill' -draw 'color 255,0 floodfill' -draw 'color 0,255 floodfill' -draw 'color 255,255 floodfill' \
  -define icon:auto-resize=48,32,16 "$public/favicon.ico"
rm -rf "$tmp"
