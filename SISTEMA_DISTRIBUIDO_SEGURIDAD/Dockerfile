# Imagen base ligera compatible con Raspberry Pi (ARM64 / ARMv7) y PC (AMD64)
FROM python:3.11-slim

# Evitar archivos .pyc y habilitar salida de logs en tiempo real en Docker
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

# Dependencias mínimas del sistema para compilación/ejecución de lxml y cryptography en ARM
RUN apt-get update && apt-get install -y --no-install-recommends \
    libxml2 \
    libxslt1.1 \
    && rm -rf /var/lib/apt/lists/*

# Copiar requirements e instalar PyTorch versión CPU (ligero, ideal para Raspberry Pi sin CUDA)
COPY requirements.txt .
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu \
    torch \
    numpy \
    pandas \
    cryptography \
    jsonschema \
    lxml

# Copiar el código fuente, esquemas, claves Fernet y particiones de datos por estación
COPY protocol.py data_prep.py run_demo_local.py test_comm_and_security.py ./
COPY schemas/ ./schemas/
COPY client/ ./client/
COPY server/ ./server/

# Crear directorios de persistencia para el servidor
RUN mkdir -p /app/server/checkpoints /app/server/logs

# Exponer el puerto TCP del Servidor Coordinador
EXPOSE 5000

# Comando por defecto (puede sobreescribirse en docker run o docker-compose)
CMD ["python", "run_demo_local.py", "--rounds", "5"]
