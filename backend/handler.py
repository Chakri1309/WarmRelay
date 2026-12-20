"""AWS Lambda entry point (API Gateway REST proxy -> Flask via serverless-wsgi).

Used only in production (AWS SAM). Local development still runs run.py.
SAM installs the packages in backend/requirements.txt; AWS's Python 3.12
runtime provides boto3/botocore for DynamoDB, Cognito, S3 and SNS.
"""
import os
import sys

# Make the bundled `app` package importable when Lambda invokes this file.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serverless_wsgi import handle_request  # noqa: E402
from app import create_app  # noqa: E402

app = create_app()


def handler(event, context):
    """API Gateway REST API (Lambda proxy) event -> Flask WSGI response."""
    return handle_request(app, event, context)
