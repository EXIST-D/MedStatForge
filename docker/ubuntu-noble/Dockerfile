# Docker Hub is intermittently unavailable in the development environment.
# This image is bootstrapped from Canonical's official OCI rootfs, then tagged
# locally and used only as the base for the fully isolated R Worker.
FROM python:3.12.10-slim-bookworm AS unpack
ADD https://partner-images.canonical.com/oci/noble/current/ubuntu-noble-oci-amd64-root.tar.gz /tmp/rootfs.tar.gz
RUN python -c "import tarfile; tarfile.open('/tmp/rootfs.tar.gz').extractall('/rootfs')"

FROM scratch AS rootfs
COPY --from=unpack /rootfs /
# The compact Canonical OCI rootfs omits a CA bundle.  Reuse the Debian
# builder's public CA bundle only for package-transport verification.
COPY --from=unpack /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt

FROM rootfs AS configured
# The default HTTP Ubuntu endpoints return 502 in this WSL Docker network.
# This signed mirror is reachable and keeps all package acquisition inside the
# image build rather than the desktop host.
RUN sed -i 's|http://archive.ubuntu.com/ubuntu|http://mirrors.aliyun.com/ubuntu|; s|http://security.ubuntu.com/ubuntu|http://mirrors.aliyun.com/ubuntu|g' /etc/apt/sources.list.d/ubuntu.sources \
    && apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*
CMD ["/bin/bash"]
