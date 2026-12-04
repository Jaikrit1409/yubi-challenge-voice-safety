FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS builder

WORKDIR /build
COPY requirements.txt requirements-semantic.txt pyproject.toml README.md ./
RUN python -m pip install --no-cache-dir --only-binary=:all: setuptools==80.9.0 wheel==0.45.1 \
    && python -m pip wheel --no-cache-dir --only-binary=:all: --wheel-dir /wheels -r requirements.txt -r requirements-semantic.txt
COPY src/ src/
RUN python -m pip wheel --no-build-isolation --no-deps --wheel-dir /wheels .

FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN --mount=type=bind,from=builder,source=/wheels,target=/wheels \
    python -m pip install --no-cache-dir --no-index --no-deps /wheels/*.whl \
    && python -m pip check

USER 10001:10001
ENTRYPOINT ["python", "-m", "voice_safety"]
CMD ["smoke"]
