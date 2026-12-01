# Base image: exact version tag, never a floating one (latest, major-only,
# trixie-slim, ...). Bump it deliberately in a merge request.
FROM debian:trixie-20261123-slim

ARG BUILD_DATE
ARG VCS_REF
ARG SUPERCRONIC_VERSION=0.2.51
ARG UID=1000
ARG USER=tsm

LABEL maintainer="The ZID Team" \
    org.opencontainers.image.title="time.IO Cron-Scheduler Image" \
    org.opencontainers.image.licenses="EUPL-1.2" \
    org.opencontainers.image.version="0.1" \
    org.opencontainers.image.revision=$VCS_REF \
    org.opencontainers.image.created=$BUILD_DATE

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl tini python3 python3-venv \
    && rm -rf /var/lib/apt/\
    && rm -rf /etc/cron.*/*

COPY --chown=${UID}:${UID} src /scripts
COPY --chown=${UID}:${UID} cron/supercronic-entrypoint.sh .
COPY --chown=${UID}:${UID} cron/supercronic-health.sh .

RUN curl -fsSLO https://github.com/aptible/supercronic/releases/download/v${SUPERCRONIC_VERSION}/supercronic-linux-amd64 \
    && chmod 755 supercronic-linux-amd64 \
    && mv supercronic-linux-amd64 /usr/local/bin/supercronic \
    && chmod 755 /supercronic-entrypoint.sh \
    && chmod 755 /supercronic-health.sh

RUN python3 -m venv /opt/venv
RUN /opt/venv/bin/pip install --no-cache-dir -r /scripts/requirements.txt
ENV PATH="/opt/venv/bin:$PATH"

RUN useradd --uid ${UID} -m -d /home/${USER} -s /bin/bash ${USER} \
    && mkdir -p /tmp/cron/rendered \
    && chown -R ${UID}:${UID} /tmp/cron

ENV PGSSLROOTCERT=/etc/ssl/certs/ca-certificates.crt
ENV STDOUT=/proc/1/fd/1
ENV STDERR=/proc/1/fd/2
ENV PYTHONPATH=/scripts/timeio

USER ${UID}

ENTRYPOINT ["tini", "--"]
CMD ["/supercronic-entrypoint.sh"]
