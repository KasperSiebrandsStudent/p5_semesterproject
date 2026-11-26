# The chat and the orchestrator in one container. Built and started by Jenkinsfile.
FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ARG EBU_GIT_COMMIT
ENV EBU_GIT_COMMIT=${EBU_GIT_COMMIT}
ENV PYTHONUNBUFFERED=1
EXPOSE 8766
CMD ["python", "-m", "ui.server", "--host", "0.0.0.0", "--port", "8766"]
