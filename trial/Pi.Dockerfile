FROM node:24-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS upstream
RUN npm install --global --no-audit --no-fund @earendil-works/pi-coding-agent@1.10.0

FROM python:3.14-slim-bookworm@sha256:b295aff0442bf828c71e01c8e6f4eab2076635fd84acc31099132efda6baffb7
ARG A2A=166ccec5b75a7da9ac72d39c3614ab2dd819c5df
ADD https://codeload.github.com/batteryshark/pi-a2a/tar.gz/${A2A} /tmp/a2a.tar.gz
RUN echo 'a2e0bac8519a92d22bd92a656d00c9f3d205c12734ec2be1193041ae733803ab  /tmp/a2a.tar.gz' | sha256sum -c - \
    && mkdir /a2a && tar -xf /tmp/a2a.tar.gz --strip-components=1 -C /a2a
COPY --from=upstream /usr/local/bin/node /usr/local/bin/node
COPY --from=upstream /usr/local/lib/node_modules/@earendil-works /usr/local/lib/node_modules/@earendil-works
RUN ln -s ../lib/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js /usr/local/bin/pi
USER 10001:10001
ENV HOME=/tmp/home
WORKDIR /tmp
ENTRYPOINT ["python", "-u", "-B", "/src/trial/demo.py"]
