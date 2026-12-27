# The Sandbox Host image: Omnigent's own host image plus what it lacks.
# Checked in the base image: Omnigent 0.27.0, Codex 0.179.0, git, gh, tmux, Node
# and bubblewrap are there; ug, the Databricks CLI and databricks-sdk are not.
# Modal sandboxes are x86_64, so only the amd64 CLI is fetched.
# v0.27.0
FROM ghcr.io/omnigent-ai/omnigent-host@sha256:78689ad1d98783c0125853a99b871ed81ad6ff678b84d097cdd1e48f56a2acb1

# Omnigent signs in to a Databricks-fronted server through databricks-sdk.
# opentelemetry-distro only has pre-releases, which pip refuses unless one is named.
RUN /opt/venv/bin/pip install --no-cache-dir "omnigent[databricks]==0.27.0" "databricks-sdk==0.180.0" "opentelemetry-distro==0.67b2"

RUN curl -fsSL -o /tmp/databricks.tar.gz https://github.com/databricks/cli/releases/download/v1.30.0/databricks_cli_1.30.0_linux_amd64.tar.gz \
 && echo "3f0d357ff57834e0fb46819ab1e02444a3c9df062060a0a527f4335f2deecb38  /tmp/databricks.tar.gz" | sha256sum -c - \
 && tar -xzf /tmp/databricks.tar.gz -C /usr/local/bin databricks \
 && rm /tmp/databricks.tar.gz \
 && databricks --version

# ug 0.2.2+6, the commit the laptops run. Its own venv keeps its dependencies away from Omnigent's.
RUN python3 -m venv /opt/ug \
 && /opt/ug/bin/pip install --no-cache-dir "git+https://github.com/databricks/unity-gateway@cee3b6c7e4cc58de93ff80c3915a29f2da294896"

# A wrapper takes the name `ug`, so every caller gets a token source (see the file).
COPY ug /usr/local/bin/ug
COPY sandbox_host.py github_access.py /opt/cloud-agent/
RUN chmod 755 /usr/local/bin/ug && ug --version

# gh gets a wrapper too, and git a credential helper: both fetch the agent's token when used.
# The empty helper drops the base image's own for github.com. `.invalid` can never be a
# real address, so GitHub links the agent's commits to nobody.
RUN mkdir -p /opt/gh/bin && mv /usr/local/bin/gh /opt/gh/bin/gh
COPY gh /usr/local/bin/gh
RUN chmod 755 /usr/local/bin/gh \
 && git config --system --add credential.https://github.com.helper "" \
 && git config --system --add credential.https://github.com.helper "!/opt/venv/bin/python /opt/cloud-agent/github_access.py credential" \
 && git config --system user.name "ixian-forge Cloud Agent" \
 && git config --system user.email "cloud-agent@ixian-forge.invalid"

WORKDIR /root
