# THROWAWAY conformance-client image. It installs the official MLflow client at BUILD time, only to check
# that our server speaks the protocol. It is never part of pyproject.toml, uv.lock or a product image, and
# nothing from it is copied into the repository: conformance.py is a black-box script written from scratch.
#   docker build --build-arg MLFLOW_SPEC='mlflow>=2.17,<3' -t mymlflow-conf-client:2x .
FROM python:3.13-slim
ARG MLFLOW_SPEC="mlflow>=3,<4"
ENV PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR=false
RUN pip install --no-cache-dir "${MLFLOW_SPEC}" scikit-learn pandas pillow
WORKDIR /conf
COPY conformance.py /conf/conformance.py
ENTRYPOINT ["python", "/conf/conformance.py"]
