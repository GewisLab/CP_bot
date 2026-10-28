FROM python:3.12-slim
WORKDIR /app
COPY requirements-materials.txt .
RUN pip install --no-cache-dir -r requirements-materials.txt
COPY writer3 ./writer3
COPY calibration_v2 ./calibration_v2
RUN useradd --system --uid 10001 materials && mkdir /data && chown materials /data
USER materials
EXPOSE 8765
VOLUME /data
CMD ["python", "-m", "writer3.material_server", "--host", "0.0.0.0", "--port", "8765", "--data-dir", "/data"]
