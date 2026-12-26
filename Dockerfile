FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libstdc++6 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m twiggy && mkdir /data && chown twiggy /data
RUN pip install --no-cache-dir 'https://github.com/abetlen/llama-cpp-python/releases/download/v0.3.38/llama_cpp_python-0.3.38-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl#sha256=9a27213ff2b65614f3a25d87cf1721829588ed475650e84ded16a8dedb033426'
ENV TWIGGY_MODEL=/app/smollm2.gguf DB=/data/twiggy.db PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
RUN python -c "import urllib.request; urllib.request.urlretrieve('https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF/resolve/09816acd5d99df7be770d85ea30822623dab342c/SmolLM2-135M-Instruct-Q4_K_M.gguf', 'smollm2.gguf')" && \
    echo '2e8040ceae7815abe0dcb3540b9995eaa1fa0d2ca9e797d0a635ae4433c68c2d  smollm2.gguf' | sha256sum -c -
COPY app.py commerce.py genie.py intent.py model.py index.html *.webp ./
COPY data/ data/
USER twiggy
RUN python -c "import model; assert model.select('crispy', ['dosa','rice']) == 'dosa'"
EXPOSE 8000
CMD ["sh","-c","exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]
