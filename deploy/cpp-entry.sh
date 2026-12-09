#!/bin/sh
set -eu
mkdir -p config
printf 'PG_CONN=host=db port=5432 dbname=a05_waternet user=a05_app password=%s
ZMQ_BIND=tcp://0.0.0.0:15555
AGG_INTERVAL_SEC=60
NOISE_QUERY_MIN=10
EPANET_INP=epanet/demo.inp
' "$PGPASSWORD" > config/engine.env
exec ./waternet_engine
