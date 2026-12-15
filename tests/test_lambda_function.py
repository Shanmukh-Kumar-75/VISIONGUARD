import importlib
import json
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


SRC_PATH = str(Path(__file__).resolve().parents[1] / "src")
FAKE_CLIENTS = {"rekognition": Mock(), "s3": Mock()}
fake_boto3 = types.ModuleType("boto3")
fake_boto3.client = lambda name: FAKE_CLIENTS[name]

sys.path.insert(0, SRC_PATH)
with patch.dict(
    os.environ,
    {"RESULTS_BUCKET": "moderation-results-bucket", "MIN_CONFIDENCE": "72"},
), patch.dict(sys.modules, {"boto3": fake_boto3}):
    lambda_function = importlib.import_module("lambda_function")


class LambdaHandlerTests(unittest.TestCase):
    def setUp(self):
        FAKE_CLIENTS["rekognition"].reset_mock()
        FAKE_CLIENTS["s3"].reset_mock()
        FAKE_CLIENTS["rekognition"].detect_moderation_labels.return_value = {
            "ModerationLabels": [
                {"Name": "Example", "ParentName": "Category", "Confidence": 93.5}
            ]
        }

    def test_decodes_s3_key_and_writes_moderation_record(self):
        event = {
            "Records": [
                {
                    "eventSource": "aws:s3",
                    "s3": {
                        "bucket": {"name": "uploads"},
                        "object": {"key": "incoming%2Ffolder%2Fphoto+one.jpg", "eTag": '"abc123"'},
                    },
                }
            ]
        }

        result = lambda_function.handler(event, None)

        FAKE_CLIENTS["rekognition"].detect_moderation_labels.assert_called_once_with(
            Image={"S3Object": {"Bucket": "uploads", "Name": "incoming/folder/photo one.jpg"}},
            MinConfidence=72,
        )
        put_args = FAKE_CLIENTS["s3"].put_object.call_args.kwargs
        self.assertEqual(put_args["Key"], "moderation-results/abc123/folder/photo one.jpg.json")
        self.assertEqual(put_args["ServerSideEncryption"], "AES256")
        saved = json.loads(put_args["Body"])
        self.assertEqual(saved["source_key"], "incoming/folder/photo one.jpg")
        self.assertEqual(saved["moderation_labels"][0]["confidence"], 93.5)
        self.assertEqual(result, {"processed": 1})

    def test_rejects_events_outside_the_upload_prefix(self):
        event = {
            "Records": [
                {
                    "eventSource": "aws:s3",
                    "s3": {
                        "bucket": {"name": "uploads"},
                        "object": {"key": "other/image.png"},
                    },
                }
            ]
        }

        with self.assertRaisesRegex(ValueError, "incoming/"):
            lambda_function.handler(event, None)

        FAKE_CLIENTS["rekognition"].detect_moderation_labels.assert_not_called()
        FAKE_CLIENTS["s3"].put_object.assert_not_called()


if __name__ == "__main__":
    unittest.main()
