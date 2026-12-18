FROM node:24-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS upstream
ARG VERSION=2.6.3
RUN npm install --global --no-audit --no-fund @opencode/cli@${VERSION}

FROM python:3.14-slim-bookworm@sha256:b295aff0442bf828c71e01c8e6f4eab2076635fd84acc31099132efda6baffb7
COPY --from=upstream /usr/local/lib/node_modules/@opencode/cli/bin/opencode.exe /usr/local/bin/opencode
USER 10001:10001
ENV HOME=/tmp/home
WORKDIR /tmp
RUN opencode --version
ENTRYPOINT ["python", "-u", "-B", "/src/trial/demo.py"]
