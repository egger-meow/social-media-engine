FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/* \
    && install -d -o 12001 -g 12001 -m 700 /creative \
    && install -d -o 12002 -g 12002 -m 700 /publisher
WORKDIR /engine
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY engine.py .
COPY sme/ sme/
COPY brands/ brands/
COPY examples/ examples/
COPY templates/ templates/
USER 12001:12001
ENTRYPOINT ["python","engine.py"]
CMD ["doctor","--json"]
