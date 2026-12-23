FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

WORKDIR /app

# Dependencias del sistema para PyMySQL y compilación
RUN apt-get update && \
    apt-get install -y --no-install-recommends gcc default-libmysqlclient-dev default-mysql-client && \
    rm -rf /var/lib/apt/lists/*

# Instalar dependencias Python desde el lockfile (resolución determinística, sin transitivas sueltas)
COPY requirements.lock .
RUN pip install --no-cache-dir --no-deps -r requirements.lock

# Copiar código fuente
COPY . .

RUN mkdir -p /app/data/migration /app/data/uploads

EXPOSE 5001

# Script de entrada: aplica migraciones y levanta gunicorn (normalizar CRLF→LF)
COPY entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh && chmod +x /entrypoint.sh

ENTRYPOINT ["/entrypoint.sh"]
