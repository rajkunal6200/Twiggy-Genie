FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m twiggy && mkdir /data && chown twiggy /data
COPY app.py commerce.py genie.py index.html *.webp ./
COPY data/ data/
ENV DB=/data/twiggy.db PYTHONDONTWRITEBYTECODE=1
USER twiggy
EXPOSE 8000
CMD ["sh","-c","exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]
