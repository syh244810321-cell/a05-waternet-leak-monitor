FROM m.daocloud.io/docker.io/library/nginx:1.28-alpine
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY vue-frontend/dist /usr/share/nginx/html
COPY VERSION.json /usr/share/nginx/html/version.json
