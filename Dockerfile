# recompute-kit MCP server — containerized, mirrors the repo.
# Bundles the verbs' toolchain (git, gh, foundry/forge, poppler) so the container is a
# self-contained recompute tool, deployable next to other NAS services.
FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive

# git + curl + poppler (pdftotext) + the GitHub CLI (gh)
RUN apt-get update && apt-get install -y --no-install-recommends \
        git curl ca-certificates bash gnupg poppler-utils unzip \
    && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
        | dd of=/usr/share/keyrings/githubcli-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
        > /etc/apt/sources.list.d/github-cli.list \
    && apt-get update && apt-get install -y --no-install-recommends gh \
    && rm -rf /var/lib/apt/lists/*

# Foundry (forge) — the recompute_repo verb's default test runner.
# Installed under /opt (world-readable) so the non-root runtime user can reach it.
# Pinned to the same release CI pins (.github/workflows/conformance.yml, foundry-toolchain `version:`), so the
# image and CI run the same forge; CI checks the two pins agree. Bare `foundryup` installs the latest release,
# which drifted to 1.10.1 while CI ran 1.5.1 (pipavlo82, #89 review, 2026-12-07). The build fails if the
# installed forge is not the pinned version.
ARG FOUNDRY_VERSION=v1.5.1
ENV FOUNDRY_DIR=/opt/foundry
RUN curl -L https://foundry.paradigm.xyz | bash \
    && /opt/foundry/bin/foundryup --install "${FOUNDRY_VERSION}" \
    && /opt/foundry/bin/forge --version | grep -F "${FOUNDRY_VERSION#v}"
ENV PATH="/opt/foundry/bin:${PATH}"

# Bun — runtime for stdio conformance adapters (e.g. the chronicle continuity gate).
# Installed under /opt for the same reason. Pinned (not the installer's default latest) so a rebuild
# can't silently pull a newer bun — same rebuild-bomb class as the unpinned pip deps below; matches CI.
ENV BUN_INSTALL=/opt/bun
RUN curl -fsSL https://bun.sh/install | bash -s "bun-v1.4.4"
ENV PATH="/opt/bun/bin:${PATH}"

# MCP SDK + OpenTimestamps client (for the 8263/precedence recipe). Pinned: unpinned mcp now
# resolves to 2.x, whose FastMCP->MCPServer rename breaks mcp/server.py at import. Exact pins
# (stricter than main's "mcp<2", which this satisfies) so the image is reproducible.
RUN pip install --no-cache-dir mcp==1.30.0 opentimestamps-client==0.8.0 pycryptodome==4.5.0

WORKDIR /app
COPY bin/ ./bin/
COPY mcp/ ./mcp/
COPY conformance/ ./conformance/
RUN chmod +x bin/*

# Drop root: run the server as an unprivileged user (blast-radius hardening).
# The toolchains live under /opt (world-readable); /app is owned by this user.
RUN useradd --create-home --uid 10001 app \
    && chown -R app:app /app
USER app

EXPOSE 7079
# server.py binds 0.0.0.0:7079 (streamable-HTTP) and pins PATH to find forge/gh/pdftotext
CMD ["python", "mcp/server.py"]
