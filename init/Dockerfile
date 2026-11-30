# Base image: exact version tag, never a floating one (latest, major-only,
# trixie-slim, ...). Bump it deliberately in a merge request.
FROM alpine:3.24.4
ARG UID=1000

ARG BUILD_DATE
ARG VCS_REF

LABEL maintainer="The ZID Team" \
    org.opencontainers.image.title="time.IO Init Image" \
    org.opencontainers.image.licenses="EUPL-1.2" \
    org.opencontainers.image.version="0.1" \
    org.opencontainers.image.revision=$VCS_REF \
    org.opencontainers.image.created=$BUILD_DATE

RUN apk add  --no-cache \
    openssh-keygen \
    openssl \
    tree
RUN adduser -u ${UID} -D tsm
COPY init.sh /init.sh
RUN chown tsm /init.sh
USER tsm
RUN mkdir /home/tsm/html
# TODO(cron-legacy): drop /tmp/volume/cron after the initial import
RUN mkdir -p /tmp/volume/minio \
    && mkdir -p /tmp/volume/cron \
    && mkdir -p /tmp/volume/database \
    && mkdir -p /tmp/volume/mqtt

CMD ["/init.sh"]