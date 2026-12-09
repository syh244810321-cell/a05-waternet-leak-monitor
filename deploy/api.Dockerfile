FROM m.daocloud.io/docker.io/library/eclipse-temurin:17-jre-jammy
RUN sed -i 's|archive.ubuntu.com|mirrors.aliyun.com|g; s|security.ubuntu.com|mirrors.aliyun.com|g' /etc/apt/sources.list && apt-get update && apt-get install -y --no-install-recommends fonts-arphic-gbsn00lp && rm -rf /var/lib/apt/lists/*
ENV REPORT_PDF_FONT_PATH=/usr/share/fonts/truetype/arphic-gbsn00lp/gbsn00lp.ttf
WORKDIR /app/java-backend
COPY artifacts/api.jar /app/api.jar
ENTRYPOINT ["java","-Xms256m","-Xmx1536m","-jar","/app/api.jar"]

