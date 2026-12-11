#!/usr/bin/env bash
# 只安装独立协议端；不修改或重启 WhaleChan、NapCat。
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
umask 077

asset=SnowLuma-v2.4.2-docker-amd64.tar
url="https://github.com/XingYunStar/snowluma/releases/download/v2.4.2/$asset"
sha256=2c84c9da24e44f75d8f3f7d6ca1289f748fd0ddb0fd33367b27b5a76f91ff5d1
image=whalechan-snowluma:v2.4.2

[[ $(uname -m) == x86_64 ]] || { echo 'This archive is AMD64 only.' >&2; exit 1; }
docker compose config --quiet

work=$(mktemp -d -- "$PWD/.install.XXXXXXXX")
trap 'rm -f -- "$work/$asset"; rmdir -- "$work"' EXIT
curl --fail --location --silent --show-error --retry 2 --connect-timeout 15 --max-time 600 "$url" -o "$work/$asset"
printf '%s  %s\n' "$sha256" "$work/$asset" | sha256sum --check

# 文件校验通过后只接受该发布镜像的预期名称，不用远端可变标签启动。
source_image=$(tar -xOf "$work/$asset" manifest.json | python3 -c '
import json, sys
tags = [tag for entry in json.load(sys.stdin) for tag in (entry.get("RepoTags") or [])]
if len(tags) != 1 or tags[0] not in {
    "motricseven7/snowluma:v2.4.2",
    "motricseven7/snowluma:v2.4.2-amd64",
    "docker.m.daocloud.io/motricseven7/snowluma:v2.4.2",
}:
    raise SystemExit(f"Unexpected SnowLuma image tags: {tags}")
print(tags[0])
')
docker load --input "$work/$asset"
docker image tag "$source_image" "$image"
docker compose up -d --pull never
docker compose ps
