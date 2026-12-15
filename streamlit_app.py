import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import PurePosixPath

import boto3
import pandas as pd
import streamlit as st
from botocore.exceptions import BotoCoreError, ClientError


MAX_UPLOAD_BYTES = 15 * 1024 * 1024
ALLOWED_TYPES = {"jpg", "jpeg", "png"}
REGION = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
BUCKET = os.environ.get("MODERATION_BUCKET")
DATABASE = os.environ.get("ATHENA_DATABASE")
TABLE = os.environ.get("ATHENA_TABLE", "image_moderation_results")
WORKGROUP = os.environ.get("ATHENA_WORKGROUP")

st.set_page_config(page_title="Image Moderation", page_icon="🛡️", layout="wide")
st.markdown(
    """
    <style>
    [data-testid="stAppViewContainer"] { background: #f5f7fb; }
    [data-testid="stHeader"] { background: transparent; }
    .main .block-container { max-width: 1180px; padding-top: 1.5rem; padding-bottom: 3rem; }
    [data-testid="stSidebar"] { background: #eef2f8; border-right: 1px solid #e1e7f0; }
    [data-testid="stSidebar"] .block-container { padding-top: 1.6rem; }
    .vg-brand { display: flex; align-items: center; gap: .8rem; margin-bottom: 1.7rem; }
    .vg-mark { display: grid; place-items: center; width: 42px; height: 42px; border-radius: 13px;
      background: #173b73; color: white; font-size: 15px; font-weight: 800; letter-spacing: .04em; }
    .vg-name { color: #17243b; font-size: 17px; font-weight: 750; line-height: 1.2; }
    .vg-subtitle { color: #78859a; font-size: 12px; margin-top: 3px; }
    .vg-eyebrow { color: #5273a6; font-size: 11px; font-weight: 800; letter-spacing: .13em; margin: .4rem 0 .4rem; }
    h1 { color: #17243b; letter-spacing: -.035em; }
    [data-testid="stMetric"] { background: #fff; padding: 1rem 1.1rem; border: 1px solid #e6ebf2;
      border-radius: 14px; box-shadow: 0 3px 12px rgba(27, 46, 77, .035); }
    [data-testid="stMetricLabel"] { color: #758198; }
    [data-testid="stMetricValue"] { color: #17243b; }
    div[data-testid="stExpander"] { background: white; border: 1px solid #e6ebf2; border-radius: 12px; }
    .stButton > button { border-radius: 9px; font-weight: 650; }
    [data-testid="stFileUploaderDropzone"] { background: #fff; border: 1px dashed #b6c4d9; border-radius: 12px; }
    </style>
    """,
    unsafe_allow_html=True,
)
st.markdown(
    """
    <div class="vg-brand">
      <div class="vg-mark">VG</div>
      <div><div class="vg-name">VISIONGUARD</div>
      <div class="vg-subtitle">Image safety workspace</div></div>
    </div>
    <div class="vg-eyebrow">MODERATION CONSOLE</div>
    """,
    unsafe_allow_html=True,
)
st.title("Image moderation")
st.caption("Review automated image checks, confidence scores, and recent uploads.")

missing = [
    name
    for name, value in (
        ("AWS_REGION", REGION),
        ("MODERATION_BUCKET", BUCKET),
        ("ATHENA_DATABASE", DATABASE),
        ("ATHENA_WORKGROUP", WORKGROUP),
    )
    if not value
]
if missing:
    st.error(f"Set the required environment variables: {', '.join(missing)}.")
    st.stop()

session = boto3.Session(region_name=REGION)
s3 = session.client("s3")
athena = session.client("athena")


def upload_images(files):
    for image in files:
        extension = PurePosixPath(image.name).suffix.lower().lstrip(".")
        if extension not in ALLOWED_TYPES:
            st.warning(f"Skipped {image.name}: only JPEG and PNG images are supported.")
            continue
        if image.size > MAX_UPLOAD_BYTES:
            st.warning(f"Skipped {image.name}: the maximum image size is 15 MB.")
            continue

        object_key = f"incoming/{uuid.uuid4().hex}-{PurePosixPath(image.name).name}"
        try:
            s3.put_object(
                Bucket=BUCKET,
                Key=object_key,
                Body=image.getvalue(),
                ContentType=image.type or "application/octet-stream",
                ServerSideEncryption="AES256",
            )
        except (BotoCoreError, ClientError) as exc:
            st.error(f"Upload failed for {image.name}: {exc}")
            continue
        st.success(f"Uploaded {image.name}. Moderation is running asynchronously.")


def run_athena_query(query):
    started = athena.start_query_execution(
        QueryString=query,
        QueryExecutionContext={"Database": DATABASE},
        WorkGroup=WORKGROUP,
    )
    query_id = started["QueryExecutionId"]
    progress = st.progress(0, text="Querying moderation results...")
    while True:
        response = athena.get_query_execution(QueryExecutionId=query_id)
        status = response["QueryExecution"]["Status"]
        state = status["State"]
        if state == "SUCCEEDED":
            progress.progress(100, text="Query complete.")
            break
        if state in {"FAILED", "CANCELLED"}:
            progress.empty()
            reason = status.get("StateChangeReason", "No failure reason was provided.")
            raise RuntimeError(f"Athena query {state.lower()}: {reason}")
        time.sleep(1)

    rows = []
    paginator = athena.get_paginator("get_query_results")
    for page in paginator.paginate(QueryExecutionId=query_id):
        rows.extend(page["ResultSet"]["Rows"])
    if not rows:
        return pd.DataFrame()

    headers = [cell.get("VarCharValue", "") for cell in rows[0]["Data"]]
    values = [
        [cell.get("VarCharValue", "") for cell in row["Data"]]
        for row in rows[1:]
    ]
    return pd.DataFrame(values, columns=headers)


with st.sidebar:
    st.subheader("Analyze images")
    st.caption("Upload JPEG or PNG files to the moderation pipeline.")
    uploads = st.file_uploader(
        "Choose JPEG or PNG images (15 MB max each)",
        type=["jpg", "jpeg", "png"],
        accept_multiple_files=True,
    )
    if st.button("Upload and analyze", disabled=not uploads):
        upload_images(uploads)
    st.divider()
    search = st.text_input("Filter by source key")
    min_confidence = st.slider(
        "Minimum label confidence",
        0,
        100,
        0,
        help=(
            "This filters stored results. Rekognition only returns labels at or above "
            "the Lambda MinimumConfidence setting (60% by default)."
        ),
    )
    flagged_only = st.checkbox("Show flagged images only")
    refresh = st.button("Refresh results", type="primary")

if "results" not in st.session_state:
    st.session_state.results = None
if refresh or st.session_state.results is None:
    query = (
        f"SELECT source_bucket, source_key, source_etag, analyzed_at, "
        f"json_format(CAST(moderation_labels AS JSON)) AS moderation_labels "
        f"FROM {TABLE} "
        "ORDER BY analyzed_at DESC LIMIT 500"
    )
    try:
        with st.spinner("Loading moderation results..."):
            st.session_state.results = run_athena_query(query)
    except (BotoCoreError, ClientError, RuntimeError) as exc:
        st.error(f"Could not load moderation results: {exc}")
        st.stop()

results = st.session_state.results
if results is None or results.empty:
    st.info("No moderation results yet. Upload an image, then refresh this view.")
    st.stop()

if search:
    results = results[results["source_key"].str.contains(search, case=False, na=False)]

parsed_results = []
for _, row in results.iterrows():
    try:
        labels = row["moderation_labels"]
        serialized_labels = [] if not labels else json.loads(labels)
        parsed_labels = []
        for label in serialized_labels:
            if isinstance(label, dict):
                parsed_labels.append(label)
            elif isinstance(label, list) and len(label) == 3:
                parsed_labels.append(
                    {
                        "name": label[0],
                        "parent_name": label[1],
                        "confidence": label[2],
                    }
                )
            else:
                raise ValueError("Unexpected moderation label format")
    except (TypeError, ValueError):
        st.warning(f"Could not parse moderation labels for {row['source_key']}.")
        continue

    qualifying = [
        label
        for label in parsed_labels
        if float(label.get("confidence", 0)) >= min_confidence
    ]
    parsed_results.append((row, parsed_labels, qualifying))

flagged_count = sum(bool(qualifying) for _, _, qualifying in parsed_results)
total_count = len(parsed_results)
unflagged_count = total_count - flagged_count
metric_columns = st.columns(3)
metric_columns[0].metric("Images reviewed", total_count)
metric_columns[1].metric("Flagged", flagged_count)
metric_columns[2].metric("Not flagged", unflagged_count)
st.caption(
    f"Latest 500 analyzed images · "
    f"Updated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"
)

visible_results = [
    item for item in parsed_results
    if not flagged_only or bool(item[2])
]
if not visible_results:
    if flagged_only:
        st.info("No flagged images match these filters.")
    elif search:
        st.info("No images match this source key.")
    else:
        st.info("No moderation results are available yet. Upload an image, then refresh.")

for row, parsed_labels, qualifying in visible_results:
    unsafe = bool(qualifying)
    title = "Flagged" if unsafe else "No labels above threshold"
    with st.expander(f"{title} · {row['source_key']}", expanded=False):
        first, second = st.columns(2)
        first.metric("Review status", "Flagged" if unsafe else "No matching labels")
        second.caption(f"Analyzed: {row['analyzed_at']}")
        if qualifying:
            label_rows = [
                {
                    "Label": label.get("name", ""),
                    "Parent": label.get("parent_name", ""),
                    "Confidence": f"{float(label.get('confidence', 0)):.1f}%",
                }
                for label in qualifying
            ]
            st.dataframe(pd.DataFrame(label_rows), hide_index=True, use_container_width=True)
        elif parsed_labels:
            st.caption("Labels exist, but none meet the selected confidence threshold.")
        else:
            st.caption("Rekognition returned no moderation labels.")
