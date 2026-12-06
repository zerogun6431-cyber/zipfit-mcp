# 집핏 ZipFit MCP 서버 (Be My Agent 빌더: Git 저장소 → Dockerfile 빌드, 컨테이너 포트 8000)
FROM python:3.13-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY zipfit ./zipfit
COPY data ./data
COPY server.py .

RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8000
CMD ["python", "server.py"]
