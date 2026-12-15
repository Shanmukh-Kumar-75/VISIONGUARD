# Cloud-Based Automated Image Moderation

A serverless image moderation pipeline built with Amazon S3, AWS Lambda, Amazon Rekognition, AWS Glue/Athena, and Streamlit.

## Architecture

1. Images uploaded to the private S3 `incoming/` prefix trigger a Lambda function.
2. Lambda calls Rekognition `DetectModerationLabels`, then writes one JSON record per image to `moderation-results/`.
3. AWS Glue exposes the JSON records as an Athena table. Athena query results are stored separately under `athena-results/`.
4. The Streamlit dashboard uploads images and queries Athena to review moderation labels and confidence scores.

The S3 notification is scoped to `incoming/`, so writing a moderation result cannot trigger another moderation run. S3 buckets have public access blocked and encryption enabled.

## Deploy AWS resources

Prerequisites: AWS CLI credentials with permission to create the resources in `template.yaml`, AWS SAM CLI, and an AWS Region where Rekognition is available.

```powershell
sam build
sam deploy --guided
```

Choose a stack name and region when prompted. The stack creates the upload/results bucket, Lambda function and role, Glue database/table, and Athena workgroup. Record the stack outputs `BucketName`, `DatabaseName`, `TableName`, and `WorkGroup`.

## Run the dashboard

Python 3.10+ is recommended. From the project directory:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:AWS_REGION = "us-east-1" # Set this to the deployment region
$env:MODERATION_BUCKET = "<BucketName output>"
$env:ATHENA_DATABASE = "<DatabaseName output>"
$env:ATHENA_TABLE = "<TableName output>"
$env:ATHENA_WORKGROUP = "<WorkGroup output>"
streamlit run streamlit_app.py
```

The dashboard uses the AWS credential chain (for example, an AWS CLI profile or an attached role). It needs permission to upload objects to `incoming/`, query Athena, and read Athena query results. It does not expose AWS credentials in the UI.

## Run with mock data

For a local UI preview without AWS credentials or services:

```powershell
$env:MOCK_AWS_DATA = "true"
streamlit run streamlit_app.py
```

Mock mode uses representative moderation results and does not upload files or make AWS calls.

## Dashboard

- The Streamlit UI includes an upload panel, summary counts, source-key and confidence filters, and a flagged-only view.
- Upload JPEG or PNG images up to 15 MB. Uploaded files are assigned unique object keys.
- Refresh the results view after uploads; moderation is asynchronous and can take a short time to appear.
- Filter results by source key and minimum label confidence. Images with no matching moderation labels are marked as having no matching labels, not guaranteed safe.
- The dashboard displays moderation labels and their confidence values; it does not delete or quarantine images automatically.
- Rekognition's minimum label confidence is set by the CloudFormation `MinimumConfidence` parameter (60% by default); lower-confidence labels are not stored.

## Cost, privacy, and operations

This deployment uses billable AWS services. Rekognition, Lambda, S3 storage/requests, Athena scans, and Glue catalog resources may incur charges. Delete the CloudFormation stack when no longer needed (first save any data you want to keep).

Uploaded images and moderation records remain in the S3 bucket; configure lifecycle policies and retention to meet your organization's privacy requirements. The dashboard displays object keys, not image contents. Review Rekognition results before making consequential decisions: moderation labels are model predictions, not a guarantee of safety.

Lambda execution failures are visible in CloudWatch Logs. The function raises errors rather than writing a success-shaped result when Rekognition or S3 operations fail.
