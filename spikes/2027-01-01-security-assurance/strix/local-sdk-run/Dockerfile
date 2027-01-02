FROM ghcr.io/usestrix/strix-sandbox@sha256:3f1bf575830745935d8102aadcf70de66e4c3df174ecc375c715c51bf81ca719

USER root
RUN mkdir -p /opt/fabriek-python /opt/fabriek-venv && chown -R pentester:pentester /opt/fabriek-python /opt/fabriek-venv
COPY requirements.txt /tmp/fabriek-requirements.txt
RUN chmod 0644 /tmp/fabriek-requirements.txt

USER pentester
ENV UV_PYTHON_INSTALL_DIR=/opt/fabriek-python
ENV LITELLM_LOCAL_MODEL_COST_MAP=True
ENV OPENHANDS_SUPPRESS_BANNER=1
RUN uv venv --python 3.12 /opt/fabriek-venv && \
    uv pip install --python /opt/fabriek-venv/bin/python --no-cache -r /tmp/fabriek-requirements.txt && \
    printf '%s\n' '/workspace/fabriek-strix-shannon-fixture/src' > /opt/fabriek-venv/lib/python3.12/site-packages/fabriek-workspace.pth && \
    /opt/fabriek-venv/bin/python -c 'import openhands.sdk, openhands.tools.terminal, yaml; print("openhands sdk import ok")'

USER root
RUN rm -f /tmp/fabriek-requirements.txt

USER pentester
