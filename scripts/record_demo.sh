#!/bin/sh
# Record docs/images/demo.gif with vhs, on the made-up library of demo_data.py.
#   brew install vhs     (or see https://github.com/charmbracelet/vhs)
#   scripts/record_demo.sh
# Nothing of the developer's real data is used, and the script never touches the network.
set -e
cd "$(dirname "$0")/.."
REPO=$PWD
DEMO=$(mktemp -d)
mkdir -p "$DEMO/bin"
uv run python scripts/demo_data.py "$DEMO" > "$DEMO/env.sh"
printf '#!/bin/sh\nexec uv run --project "%s" skud "$@"\n' "$REPO" > "$DEMO/bin/skud"
chmod +x "$DEMO/bin/skud"
printf 'export PATH="%s/bin:$PATH"\n' "$DEMO" >> "$DEMO/env.sh"
DEMO_ENV="$DEMO/env.sh" vhs scripts/demo.tape
echo "wrote docs/images/demo.gif (temporary data: $DEMO)"
