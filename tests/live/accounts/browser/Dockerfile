# Headless browser for the passkey test. It runs with the instance's CA in the NSS store, so certificate validation
# stays on.
FROM mcr.microsoft.com/playwright/python:v1.55.0-noble@sha256:640d578aae63cfb632461d1b0aecb01414e4e020864ac3dd45a868dc0eff3078
RUN apt-get update && apt-get install -y --no-install-recommends libnss3-tools && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir playwright==1.55.0
COPY passkey.py /app/passkey.py
CMD ["python3", "/app/passkey.py"]
