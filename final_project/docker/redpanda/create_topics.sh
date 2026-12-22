#!/bin/sh
set -eu

rpk() {
    docker compose exec -T redpanda rpk "$@"
}

create_topic() {
    count=$(rpk topic list | awk -v topic="$1" '$1 == topic {print $2}')
    if [ -z "$count" ]; then
        rpk topic create "$1" -p "$2" -r 1
    elif [ "$count" != "$2" ]; then
        echo "$1 has $count partitions, expected $2" >&2
        exit 1
    fi
    rpk topic describe "$1" -s
}

create_topic moderation.requests 3
create_topic moderation.requests.dlq 1
