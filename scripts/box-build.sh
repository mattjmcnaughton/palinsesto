#!/usr/bin/env bash
# Build a self-contained Amp Box release in ./box-release: a relocatable
# CPython, the locked runtime dependencies plus palinsesto (with the built SPA),
# and nothing else. No source tree, tests, fixtures, databases or credentials.
set -euo pipefail

out=box-release
rm -rf "$out" .box-build
mkdir -p "$out" .box-build

pnpm --dir src/palinsesto/web/frontend install --frozen-lockfile
pnpm --dir src/palinsesto/web/frontend build

# python-build-standalone interpreters run from any path.
uv python install 3.12 --install-dir .box-build/python --no-bin
cp -a .box-build/python/cpython-3.12*/. "$out/python"
python="$out/python/bin/python3"

uv export --frozen --no-dev --no-emit-project --no-header -o .box-build/requirements.txt
uv pip install --python "$python" --target "$out/site" --require-hashes -r .box-build/requirements.txt
uv build --wheel --out-dir .box-build/dist
uv pip install --python "$python" --target "$out/site" --no-deps .box-build/dist/palinsesto-*.whl

# The release is read-only on the Box, so Python can't cache bytecode there:
# without this, every start compiles about 6,500 modules from source (8 to 17
# seconds) and misses the deploy's 10-second wait for the port. Unchecked
# hashes skip the source timestamp check, which unpacking could invalidate.
"$python" -m compileall -q -j 0 --invalidation-mode unchecked-hash \
  "$out/python/lib/python3.12" "$out/site" >/dev/null

test -f "$out/site/palinsesto/web/frontend/dist/index.html"
test -f "$out/site/certifi/cacert.pem"
test -n "$(find "$out/site/palinsesto/__pycache__" -name 'app.*.pyc')"
rm -rf .box-build
