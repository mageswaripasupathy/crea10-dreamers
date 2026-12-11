"""VideoLocalizationAgent storage service.

S3 replacement for the original Google Cloud Storage service. Uses
boto3 with ambient AWS credentials (CLI config / IAM role) - no keys
are ever read from or written to code.
"""

import logging
import os
import pathlib
from typing import Optional, Sequence

import boto3

import config as ConfigService


def _client():
    return boto3.client("s3", region_name=ConfigService.AWS_REGION)


def download_s3_file(
    key: str,
    bucket_name: str,
    output_dir: str,
) -> Optional[str]:
    """Downloads a file from S3 and returns its local path, or None if missing."""
    s3 = _client()
    destination_file_name = str(pathlib.Path(output_dir, pathlib.Path(key).name))
    try:
        s3.download_file(bucket_name, key, destination_file_name)
    except s3.exceptions.ClientError as e:
        logging.warning("DOWNLOAD - Could not find key %r in bucket %r: %s", key, bucket_name, e)
        return None
    logging.info("DOWNLOAD - Fetched %r from bucket %r.", key, bucket_name)
    return destination_file_name


def upload_s3_file(
    file_path: str,
    destination_key: str,
    bucket_name: str,
) -> None:
    """Uploads a local file to the given S3 bucket/key."""
    s3 = _client()
    s3.upload_file(file_path, bucket_name, destination_key)
    logging.info("UPLOAD - Uploaded %r.", destination_key)


def upload_s3_dir(
    source_directory: str,
    bucket_name: str,
    target_prefix: str,
) -> None:
    """Uploads every file in a local directory to an S3 prefix."""
    s3 = _client()
    directory_path = pathlib.Path(source_directory)
    for file_path in directory_path.rglob("*"):
        if not file_path.is_file():
            continue
        relative = file_path.relative_to(source_directory)
        key = f"{target_prefix}/{relative}"
        s3.upload_file(str(file_path), bucket_name, key)
        logging.info("UPLOAD - Uploaded %r.", key)


def filter_files(
    bucket_name: str,
    prefix: str,
    suffix: str = "",
) -> Sequence[str]:
    """Lists S3 keys under a prefix, optionally filtered by suffix."""
    s3 = _client()
    paginator = s3.get_paginator("list_objects_v2")
    result = []
    for page in paginator.paginate(Bucket=bucket_name, Prefix=prefix):
        for obj in page.get("Contents", []):
            if not suffix or obj["Key"].endswith(suffix):
                result.append(obj["Key"])
    return result


def delete_s3_file(key: str, bucket_name: str) -> None:
    """Deletes a single object from S3."""
    s3 = _client()
    s3.delete_object(Bucket=bucket_name, Key=key)
    logging.info("DELETE - Deleted %r from bucket %r.", key, bucket_name)


def download_s3_dir(bucket_name: str, prefix: str, output_dir: str) -> int:
    """Downloads every object under an S3 prefix to a local directory."""
    s3 = _client()
    os.makedirs(output_dir, exist_ok=True)
    paginator = s3.get_paginator("list_objects_v2")
    count = 0
    normalized_prefix = prefix if prefix.endswith("/") else f"{prefix}/"
    for page in paginator.paginate(Bucket=bucket_name, Prefix=normalized_prefix):
        for obj in page.get("Contents", []):
            if obj["Key"] == normalized_prefix:
                continue
            relative = obj["Key"][len(normalized_prefix):]
            destination = str(pathlib.Path(output_dir, relative))
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            s3.download_file(bucket_name, obj["Key"], destination)
            count += 1
    logging.info("DOWNLOAD - Fetched %d files from %r/%r.", count, bucket_name, prefix)
    return count
