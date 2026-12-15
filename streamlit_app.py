import json
import os
import time
import uuid
from html import escape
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
DEMO_MODE = os.environ.get("MOCK_AWS_DATA", "").strip().lower() in {"1", "true", "yes"}
if DEMO_MODE:
    REGION = REGION or "us-east-1"
    BUCKET = BUCKET or "mock-moderation-bucket"
    DATABASE = DATABASE or "mock_moderation"
    WORKGROUP = WORKGROUP or "mock-moderation-workgroup"

st.set_page_config(page_title="Image Moderation", page_icon="🛡️", layout="wide")
mode_label = "Demo environment" if DEMO_MODE else "Live environment"
st.markdown(
    r"""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@600;700;800&display=swap');
    :root {
      --ink: #171c26; --subtle: #737b8a; --line: #e7e9ed;
      --canvas: #f7f7f5; --paper: #ffffff; --accent: #f15a45;
      --green: #2f7d68; --amber: #a85d24;
    }
    html, body, [class*="css"] { font-family: "DM Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
    [data-testid="stAppViewContainer"] { background: var(--canvas); }
    [data-testid="stHeader"] { height: 0; background: transparent; }
    [data-testid="stToolbar"], [data-testid="stDecoration"] { display: none; }
    [data-testid="stSidebar"] {
      width: 286px; background: var(--paper); border-right: 1px solid var(--line);
    }
    [data-testid="stSidebar"] > div { padding: 0 22px 28px; }
    [data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap: 10px; }
    [data-testid="stSidebar"] h2, [data-testid="stSidebar"] h3 { color: var(--ink); font-family: Manrope, sans-serif; }
    [data-testid="stSidebar"] p, [data-testid="stSidebar"] label, [data-testid="stSidebar"] small { color: var(--subtle); }
    .main .block-container {
      max-width: 1220px; padding: 25px 38px 48px 42px;
    }
    .vg-brand {
      height: 72px; display: flex; align-items: center; gap: 11px;
      border-bottom: 1px solid var(--line); margin: 0 -22px 24px; padding: 0 22px;
    }
    .vg-mark {
      width: 38px; height: 38px; display: grid; place-items: center; border-radius: 10px;
      background: var(--ink); color: #fff; font-family: Manrope, sans-serif;
      font-size: 12px; font-weight: 800;
    }
    .vg-name { color: var(--ink); font-family: Manrope, sans-serif; font-size: 14px; font-weight: 800; letter-spacing: -.01em; }
    .vg-subtitle { color: #9a9faa; font-size: 11px; margin-top: 2px; }
    .vg-hero { display: flex; align-items: flex-end; justify-content: space-between; margin: 2px 0 25px; }
    .vg-kicker { color: #9a6b58; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .12em; margin-bottom: 8px; }
    .vg-hero h1 { margin: 0; color: var(--ink); font-family: Manrope, sans-serif; font-size: 34px; line-height: 1.08; letter-spacing: -.045em; }
    .vg-hero p { margin: 9px 0 0; color: var(--subtle); font-size: 13px; }
    .vg-mode {
      display: inline-flex; align-items: center; gap: 7px; border: 1px solid var(--line);
      background: var(--paper); color: #657082; border-radius: 6px; padding: 7px 9px;
      font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: .07em;
    }
    .vg-mode:before { content: ""; width: 6px; height: 6px; border-radius: 50%; background: #46a17d; }
    [data-testid="stFileUploaderDropzone"] {
      border: 1px dashed #ccd0d7; border-radius: 10px; background: #fbfbfa;
      min-height: 104px;
    }
    [data-testid="stFileUploaderDropzone"] button {
      border: 0; background: var(--ink); color: #fff; border-radius: 7px;
    }
    [data-testid="stFileUploader"] small { color: #9a9faa; }
    [data-testid="stButton"] button {
      width: 100%; height: 40px; border-radius: 7px; border: 1px solid #dfe2e7;
      color: var(--ink); font-size: 12px; font-weight: 700;
    }
    [data-testid="stButton"] button[kind="primary"] {
      border: 0; background: var(--accent); color: #fff;
    }
    [data-testid="stSidebar"] hr { margin: 14px 0; border-color: var(--line); }
    [data-baseweb="slider"] div[role="slider"] { background: var(--accent); }
    [data-testid="stCheckbox"] label { color: #414855; font-size: 12px; }
    [data-testid="stTextInput"] input { border-radius: 7px; border-color: #dde1e7; background: #fbfbfa; }
    [data-testid="stTextInput"] input:focus { border-color: #aeb4bf; box-shadow: 0 0 0 2px #edeef0; }
    @media (max-width: 900px) {
      [data-testid="stSidebar"] { width: 240px; }
      .main .block-container { padding: 20px 22px 40px; }
      .vg-hero h1 { font-size: 29px; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)
with st.sidebar:
    st.markdown(
        """
        <div class="vg-brand">
          <div class="vg-mark">VG</div>
          <div><div class="vg-name">VISIONGUARD</div>
          <div class="vg-subtitle">Image safety workspace</div></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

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

st.markdown(
    f"""
    <div class="vg-hero">
      <div>
        <div class="vg-kicker">Review queue</div>
        <h1>Image moderation</h1>
        <p>Review automated image checks, confidence scores, and recent uploads.</p>
      </div>
      <div class="vg-mode">{mode_label}</div>
    </div>
    """,
    unsafe_allow_html=True,
)

if DEMO_MODE:
    s3 = None
    athena = None
else:
    session = boto3.Session(region_name=REGION)
    s3 = session.client("s3")
    athena = session.client("athena")


def mock_results():
    now = datetime.now(timezone.utc)
    rows = [
        {
            "source_bucket": BUCKET,
            "source_key": "incoming/resort-pool.jpg",
            "source_etag": "etag-001",
            "analyzed_at": now.isoformat(),
            "moderation_labels": json.dumps([]),
        },
        {
            "source_bucket": BUCKET,
            "source_key": "incoming/product-launch.png",
            "source_etag": "etag-002",
            "analyzed_at": now.isoformat(),
            "moderation_labels": json.dumps([
                {"name": "Explicit Nudity", "parent_name": "Nudity", "confidence": 91.7},
                {"name": "Suggestive", "parent_name": "Nudity", "confidence": 64.2},
            ]),
        },
        {
            "source_bucket": BUCKET,
            "source_key": "incoming/street-event.jpg",
            "source_etag": "etag-003",
            "analyzed_at": now.isoformat(),
            "moderation_labels": json.dumps([
                {"name": "Weapons", "parent_name": "Violence", "confidence": 78.4},
            ]),
        },
    ]
    return pd.DataFrame(rows)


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
        if DEMO_MODE:
            st.success(f"Uploaded {image.name} in mock mode. Moderation is running asynchronously.")
            continue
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
    st.subheader("Upload media")
    st.caption("Add images to the moderation pipeline.")
    uploads = st.file_uploader(
        "Choose JPEG or PNG",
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
    try:
        with st.spinner("Loading moderation results..."):
            if DEMO_MODE:
                st.session_state.results = mock_results()
            else:
                query = (
                    f"SELECT source_bucket, source_key, source_etag, analyzed_at, "
                    f"json_format(CAST(moderation_labels AS JSON)) AS moderation_labels "
                    f"FROM {TABLE} "
                    "ORDER BY analyzed_at DESC LIMIT 500"
                )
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
visible_results = [
    item for item in parsed_results
    if not flagged_only or bool(item[2])
]

summary_html = f"""
<style>
.vg-summary {{
  width: 100%; box-sizing: border-box; display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 0 0 20px;
}}
.vg-stat {{
  min-height: 88px; box-sizing: border-box; background: #fff; border: 1px solid #e5e7ea;
  border-radius: 9px; padding: 17px 18px;
}}
.vg-stat-label {{ color: #858b96; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .07em; }}
.vg-stat-value {{ color: #171c26; font-family: Manrope, sans-serif; font-size: 29px; line-height: 1; font-weight: 800; margin-top: 12px; }}
.vg-results-meta {{
  display: flex; align-items: center; justify-content: space-between; margin: 24px 1px 9px;
  color: #969ba5; font-size: 10px; text-transform: uppercase; letter-spacing: .07em;
}}
.vg-results-meta strong {{ color: #5f6672; font-size: 10px; }}
.vg-record {{
  background: #fff; border: 1px solid #e5e7ea; border-radius: 8px; margin-bottom: 7px;
  overflow: hidden;
}}
.vg-record summary {{
  list-style: none; min-height: 62px; box-sizing: border-box; display: flex; align-items: center;
  justify-content: space-between; gap: 16px; padding: 12px 15px; cursor: pointer;
}}
.vg-record summary::-webkit-details-marker {{ display: none; }}
.vg-record summary:hover {{ background: #fafafa; }}
.vg-record-title {{ display: flex; align-items: center; gap: 11px; min-width: 0; }}
.vg-status-dot {{ width: 7px; height: 7px; flex: 0 0 auto; border-radius: 50%; }}
.vg-status-dot.flagged {{ background: #d05245; box-shadow: 0 0 0 4px #fbedea; }}
.vg-status-dot.clean {{ background: #4a9078; box-shadow: 0 0 0 4px #edf5f1; }}
.vg-file {{ min-width: 0; }}
.vg-file-name {{ color: #242936; font-size: 12px; font-weight: 700; overflow: hidden; text-overflow: ellipsis; }}
.vg-file-time {{ color: #989da7; font-size: 10px; margin-top: 4px; }}
.vg-badge {{
  flex: 0 0 auto; border-radius: 5px; padding: 6px 8px; font-size: 9px; font-weight: 800;
  text-transform: uppercase; letter-spacing: .05em;
}}
.vg-badge.flagged {{ background: #fcede9; color: #ad493e; }}
.vg-badge.clean {{ background: #edf5f1; color: #3d765f; }}
.vg-record-body {{ border-top: 1px solid #eff0f2; padding: 14px 18px 16px 33px; }}
.vg-label-table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
.vg-label-table th {{ text-align: left; color: #999faa; font-size: 9px; text-transform: uppercase; letter-spacing: .07em; padding: 0 8px 7px; }}
.vg-label-table td {{ border-top: 1px solid #eff0f2; color: #343944; padding: 9px 8px; }}
.vg-confidence {{ font-weight: 800; color: #b44e43; }}
.vg-empty {{ background: #fff; border: 1px solid #e5e7ea; border-radius: 8px; padding: 28px; color: #747b87; text-align: center; }}
@media (max-width: 900px) {{
  [data-testid="stSidebar"] {{ width: 220px; }}
  .main .block-container {{ padding-left: 1.5rem; padding-right: 1.5rem; }}
  .vg-summary {{ grid-template-columns: 1fr; }}
}}
</style>
<div class="vg-summary">
  <div class="vg-stat"><div class="vg-stat-label">Images reviewed</div><div class="vg-stat-value">{total_count}</div></div>
  <div class="vg-stat"><div class="vg-stat-label">Flagged</div><div class="vg-stat-value">{flagged_count}</div></div>
  <div class="vg-stat"><div class="vg-stat-label">Not flagged</div><div class="vg-stat-value">{unflagged_count}</div></div>
</div>
<div class="vg-results-meta">
  <strong>{len(visible_results)} RESULTS</strong>
  <span>Updated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}</span>
</div>
"""

records_html = []
for row, parsed_labels, qualifying in visible_results:
    unsafe = bool(qualifying)
    status_class = "flagged" if unsafe else "clean"
    status_label = "Flagged" if unsafe else "No matching labels"
    source_key = escape(str(row["source_key"]))
    try:
        analyzed_at = escape(
            datetime.fromisoformat(str(row["analyzed_at"]).replace("Z", "+00:00"))
            .astimezone(timezone.utc)
            .strftime("%Y-%m-%d %H:%M UTC")
        )
    except (TypeError, ValueError):
        analyzed_at = escape(str(row["analyzed_at"]))

    if qualifying:
        label_rows = "".join(
            "<tr>"
            f"<td>{escape(str(label.get('name', '')))}</td>"
            f"<td>{escape(str(label.get('parent_name', '') or '—'))}</td>"
            f"<td class=\"vg-confidence\">{float(label.get('confidence', 0)):.1f}%</td>"
            "</tr>"
            for label in qualifying
        )
        body = (
            "<table class=\"vg-label-table\"><thead><tr>"
            "<th>Label</th><th>Category</th><th>Confidence</th>"
            f"</tr></thead><tbody>{label_rows}</tbody></table>"
        )
    elif parsed_labels:
        body = "<div style=\"color:#69758a;font-size:12px\">Labels exist, but none meet the selected confidence threshold.</div>"
    else:
        body = "<div style=\"color:#69758a;font-size:12px\">Rekognition returned no moderation labels.</div>"

    records_html.append(
        f"<details class=\"vg-record\">"
        f"<summary><div class=\"vg-record-title\"><span class=\"vg-status-dot {status_class}\"></span>"
        f"<div class=\"vg-file\"><div class=\"vg-file-name\">{source_key}</div>"
        f"<div class=\"vg-file-time\">Analyzed {analyzed_at}</div></div></div>"
        f"<span class=\"vg-badge {status_class}\">{escape(status_label)}</span></summary>"
        f"<div class=\"vg-record-body\">{body}</div></details>"
    )

if not visible_results:
    if flagged_only:
        empty_message = "No flagged images match these filters."
    elif search:
        empty_message = "No images match this source key."
    else:
        empty_message = "No moderation results are available yet."
    records_html.append(f'<div class="vg-empty">{escape(empty_message)}</div>')

st.markdown(summary_html + "".join(records_html), unsafe_allow_html=True)
