#!/bin/sh
# End-to-end checks for headless keyring support inside an unkernel guest.
#
# The host mounts the built wheel at /wheels (read-only). The guest has no
# D-Bus session bus and no Secret Service provider, which is the environment
# that the headless extra is meant to support.
set -eu

export NO_COLOR=1
export XDG_DATA_HOME=/tmp/kleys-data
# Keep the uv tool executable on PATH even though XDG_DATA_HOME is custom.
export UV_TOOL_BIN_DIR="$HOME/.local/bin"

WHEEL=$(ls /wheels/kleys-*.whl | head -n1)
echo "wheel: $WHEEL"

# 1. Without a keyring backend, the error must explain how to fix it.
uv venv -q /tmp/noextra
uv pip install -q --python /tmp/noextra/bin/python "$WHEEL"

if /tmp/noextra/bin/kleys show --key e2e >/tmp/noextra.out 2>&1; then
    echo "FAIL: expected a keyring error without a backend"
    exit 1
fi
grep -q 'uvx --with keyrings.alt' /tmp/noextra.out
grep -q 'kleys\[headless\]' /tmp/noextra.out
grep -q 'apt installs packages for the system Python only' /tmp/noextra.out
echo "no-extra message: ok"

# 2. The uvx advice must work.
printf 'TOKEN=e2e-uvx\n' >/tmp/s.env
echo y |
    KLEYS_PASSWORD=e2e uvx -q --with keyrings.alt --from "$WHEEL" \
        kleys store --key e2e -f /tmp/s.env
KLEYS_PASSWORD=e2e uvx -q --with keyrings.alt --from "$WHEEL" \
    kleys show --key e2e >/tmp/uvx.out 2>&1
grep -q 'TOKEN=e2e-uvx' /tmp/uvx.out
grep -q 'file-backed keyring' /tmp/uvx.out
echo "uvx: ok"

# 3. The uv tool advice must work.
uv tool install -q --force "kleys[headless] @ file://$WHEEL"
KLEYS_PASSWORD=e2e kleys show --key e2e >/tmp/tool.out 2>&1
grep -q 'TOKEN=e2e-uvx' /tmp/tool.out
grep -q 'file-backed keyring' /tmp/tool.out
echo "uv tool: ok"

# 4. Doctor must report the effective backend and environment.
kleys doctor >/tmp/doctor.out 2>&1
grep -q 'Backend:' /tmp/doctor.out
grep -q 'File-backed:          yes' /tmp/doctor.out
grep -q 'D-Bus/Secret Service: unavailable' /tmp/doctor.out
echo "doctor: ok"

echo "all headless checks passed"
