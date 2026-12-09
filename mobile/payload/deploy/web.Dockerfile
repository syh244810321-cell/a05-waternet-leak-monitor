FROM m.daocloud.io/docker.io/library/nginx:1.28-alpine
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY dist/build/h5 /usr/share/nginx/html
COPY VERSION.json /usr/share/nginx/html/version.json
