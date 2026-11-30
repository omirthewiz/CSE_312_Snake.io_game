FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# No per-message compression: compressing every update for every player cost
# ~1 ms each (40 ms per tick with 40 players) on the 1-CPU server; updates are
# already small (~10 KB), so sending them uncompressed is cheaper overall.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "3000", "--ws-per-message-deflate", "false"]
