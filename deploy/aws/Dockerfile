# AWS Lambda container image: FastAPI + MCP via Mangum.  Build context = repo root (see template.yaml Metadata).
FROM public.ecr.aws/lambda/python:3.12

COPY requirements.txt ${LAMBDA_TASK_ROOT}/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY bankmcp ${LAMBDA_TASK_ROOT}/bankmcp
COPY deploy/aws/lambda_handler.py ${LAMBDA_TASK_ROOT}/lambda_handler.py

ENV BANK_ENVIRONMENT=aws
CMD ["lambda_handler.handler"]
