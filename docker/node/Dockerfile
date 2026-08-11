# Internal Node builder image. It is constructed from a Canonical rootfs plus
# the official Node.js distribution, avoiding any dependency on host Node or
# a Docker Hub Node base image.
FROM medstatforge/ubuntu-noble:24.04
ADD https://nodejs.org/dist/v22.14.0/node-v22.14.0-linux-x64.tar.xz /tmp/node.tar.xz
RUN apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends xz-utils \
    && mkdir -p /opt/node \
    && tar -xJf /tmp/node.tar.xz --strip-components=1 -C /opt/node \
    && ln -s /opt/node/bin/node /usr/local/bin/node \
    && ln -s /opt/node/bin/npm /usr/local/bin/npm \
    && ln -s /opt/node/bin/npx /usr/local/bin/npx \
    && rm -rf /var/lib/apt/lists/* /tmp/node.tar.xz
CMD ["node", "--version"]
