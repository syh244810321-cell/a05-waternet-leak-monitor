#!/usr/bin/env bash
set -Eeuo pipefail

# A05 App 移动端 H5 发布：20261022.1 -> 20261121.1
# 变更：首页 KPI/分区卡、漏损统计页优先使用近 5 分钟实时产销差（与 Web 同源）。
# 仅替换 a05-mobile 的 web 容器；不影响 A05 主站 / api / 湖州。

root=/opt/a05-mobile
base="$root/releases/a05-mobile-20261022.1"
tag=20261121.1
release="$root/releases/a05-mobile-$tag"
payload=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
bind_ip=$(docker inspect -f '{{(index (index .NetworkSettings.Ports "80/tcp") 0).HostIp}}' a05-mobile-web-1 2>/dev/null || true)
bind_ip=${bind_ip:-192.168.0.243}

[[ -d "$base" && ! -e "$release" ]]
cp -a "$base" "$release"
rm -rf "$release/dist/build/h5"
cp -a "$payload/h5" "$release/dist/build/h5"
cp -a "$payload/app/." "$release/app/"
cp "$payload/VERSION.json" "$release/VERSION.json"
cp "$payload/deploy/nginx.conf" "$release/deploy/nginx.conf"
cp "$payload/deploy/web.Dockerfile" "$release/deploy/web.Dockerfile"
cp "$payload/compose.yaml" "$release/compose.yaml"

docker build -f "$release/deploy/web.Dockerfile" -t "a05-mobile-web:$tag" "$release"
docker run --rm --network none "a05-mobile-web:$tag" nginx -t

rollback() {
    local result=$?
    trap - EXIT
    if (( result != 0 )); then
        echo 'A05 mobile checks failed. Restoring the prior web container.' >&2
        APP_BIND_IP="$bind_ip" docker compose -p a05-mobile -f "$base/compose.yaml" up -d --no-build web || true
    fi
    exit "$result"
}
trap rollback EXIT

APP_BIND_IP="$bind_ip" docker compose -p a05-mobile -f "$release/compose.yaml" up -d --no-build web
for ((attempt=0; attempt<20; attempt++)); do
    if [[ "$(curl -fsS --max-time 4 "http://$bind_ip:8090/healthz" || true)" == "a05-mobile-$tag" ]]; then
        trap - EXIT
        echo "A05 mobile $tag active on $bind_ip:8090"
        exit 0
    fi
    sleep 2
done
exit 1
