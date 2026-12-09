FROM m.daocloud.io/docker.io/library/python:3.12-slim
ENV PYTHONUNBUFFERED=1
COPY deploy/ai-python.requirements.txt deploy/IOT-Simulate.requirements.txt /tmp/
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r /tmp/ai-python.requirements.txt -r /tmp/IOT-Simulate.requirements.txt psycopg2-binary==2.9.10
WORKDIR /app
COPY ai-python ./ai-python
COPY IOT-Simulate ./IOT-Simulate
COPY seed.sql ./
COPY deploy/seed_once.py ./
