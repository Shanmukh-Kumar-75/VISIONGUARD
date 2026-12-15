import json
import os
from datetime import datetime, timezone
from urllib.parse import unquote_plus

import boto3


rekognition = boto3.client("rekognition")
s3 = boto3.client("s3")

RESULTS_BUCKET = os.environ["RESULTS_BUCKET"]
RESULTS_PREFIX = os.environ.get("RESULTS_PREFIX", "moderation-results/")
MIN_CONFIDENCE = float(os.environ.get("MIN_CONFIDENCE", "60"))


def handler(event, context):
    """Analyze each uploaded image and persist one Athena-readable JSON record."""
    for record in event.get("Records", []):
        if record.get("eventSource") != "aws:s3":
            raise ValueError("Unsupported event source")

        source_bucket = record["s3"]["bucket"]["name"]
        source_key = unquote_plus(record["s3"]["object"]["key"])
        if not source_key.startswith("incoming/"):
            raise ValueError("Image event did not originate from incoming/")

        response = rekognition.detect_moderation_labels(
            Image={"S3Object": {"Bucket": source_bucket, "Name": source_key}},
            MinConfidence=MIN_CONFIDENCE,
        )
        labels = [
            {
                "name": label["Name"],
                "parent_name": label.get("ParentName", ""),
                "confidence": label["Confidence"],
            }
            for label in response.get("ModerationLabels", [])
        ]

        source_etag = record["s3"]["object"].get("eTag", "").strip('"')
        result = {
            "source_bucket": source_bucket,
            "source_key": source_key,
            "source_etag": source_etag,
            "analyzed_at": datetime.now(timezone.utc).isoformat(),
            "moderation_labels": labels,
        }
        result_key = f"{RESULTS_PREFIX}{source_etag}/{source_key.removeprefix('incoming/')}.json"
        s3.put_object(
            Bucket=RESULTS_BUCKET,
            Key=result_key,
            Body=json.dumps(result, separators=(",", ":")).encode("utf-8"),
            ContentType="application/json",
            ServerSideEncryption="AES256",
        )

    return {"processed": len(event.get("Records", []))}
