FROM m.daocloud.io/docker.io/library/debian:trixie-slim AS builder
RUN sed -i 's|deb.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources && apt-get update && apt-get install -y --no-install-recommends g++ cmake pkg-config libpqxx-dev libzmq3-dev cppzmq-dev && rm -rf /var/lib/apt/lists/*
RUN apt-get update && apt-get install -y --no-install-recommends make && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY cpp-engine/CMakeLists.txt ./
COPY cpp-engine/src ./src
COPY cpp-engine/include ./include
COPY cpp-engine/config ./config
COPY cpp-engine/epanet ./epanet
RUN cmake -S . -B /build -DCMAKE_BUILD_TYPE=Release && cmake --build /build -j2
FROM m.daocloud.io/docker.io/library/debian:trixie-slim
RUN sed -i 's|deb.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources && apt-get update && apt-get install -y --no-install-recommends libpqxx-7.10 libzmq5 && rm -rf /var/lib/apt/lists/*
WORKDIR /app/cpp-engine/build
COPY --from=builder /build/waternet_engine ./
COPY cpp-engine/build/epanet ./epanet
COPY deploy/cpp-entry.sh /entry.sh
RUN chmod 755 /entry.sh
ENTRYPOINT ["/entry.sh"]

