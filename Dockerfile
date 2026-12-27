FROM python:3.12-slim
WORKDIR /app
RUN python -m pip install --no-cache-dir "PyYAML>=6.0.2,<7"
COPY LICENSE ./
COPY http_release_gate/*.py ./http_release_gate/
USER 65532:65532
ENTRYPOINT ["python", "-B", "-m", "http_release_gate"]
