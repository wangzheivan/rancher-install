FROM python:3.12-slim

WORKDIR /root/rancher-install

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl wget openssh-client ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

ENV RANCHER_INSTALL_DATA_DIR=/root/rancher-install/data
EXPOSE 8080

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]

