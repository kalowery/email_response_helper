FROM python:3.12-slim

ARG PACKAGE_NAME=email_response_helper

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PACKAGE_NAME=${PACKAGE_NAME}

WORKDIR /app

COPY requirements.txt /app/${PACKAGE_NAME}/requirements.txt
RUN pip install --no-cache-dir -r /app/${PACKAGE_NAME}/requirements.txt

COPY . /app/${PACKAGE_NAME}

EXPOSE 8090

CMD ["/bin/sh", "-c", "uvicorn ${PACKAGE_NAME}.app:app --host 0.0.0.0 --port 8090"]
