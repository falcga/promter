FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 DB=/data/shows.db
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /data && chown 10001:10001 /data
COPY app.py model.py rig.npz index.html ./
USER 10001:10001
EXPOSE 8080
CMD ["gunicorn","--preload","--bind=0.0.0.0:8080","--workers=2","--threads=3","--timeout=15","--worker-tmp-dir=/tmp","app:app"]
