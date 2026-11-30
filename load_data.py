import json
import os
from datetime import date, timedelta
from html.parser import HTMLParser
from tempfile import NamedTemporaryFile
from urllib.parse import urljoin

import brotli
import pandas as pd
import requests
from dotenv import load_dotenv
from minio import Minio
from minio.error import S3Error
from requests.adapters import HTTPAdapter
from tqdm import tqdm
from urllib3.util.retry import Retry

load_dotenv()


def env(name: str) -> str:
    try:
        return os.environ[name]
    except KeyError:
        raise SystemExit(f"Missing {name} in environment (see .env.example)") from None


BASE_URL = "https://open-bus-siri-requester.hasadna.org.il"
BUCKET_NAME = env("S3_BUCKET")
S3_REGION = env("S3_REGION")
S3 = Minio(
    f"s3.{S3_REGION}.amazonaws.com",
    access_key=env("AWS_ACCESS_KEY_ID"),
    secret_key=env("AWS_SECRET_ACCESS_KEY"),
    region=S3_REGION,
    secure=True,
)


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.hrefs.append(href)


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers["Accept-Encoding"] = "identity"
    session.mount(
        "https://",
        HTTPAdapter(
            max_retries=Retry(
                total=5,
                backoff_factor=0.5,
                status_forcelist=(429, 500, 502, 503, 504),
            )
        ),
    )
    return session


def list_links(session, folder_url):
    response = session.get(folder_url, timeout=30)
    response.raise_for_status()

    parser = Links()
    parser.feed(response.text)
    return [urljoin(folder_url, href) for href in parser.hrefs]


def parse_snapshot(feed, snapshot_url):
    service = feed.get("Siri", {}).get("ServiceDelivery", {})
    response_timestamp = service.get("ResponseTimestamp")

    for delivery in service.get("StopMonitoringDelivery", []):
        for visit in delivery.get("MonitoredStopVisit", []):
            journey = visit.get("MonitoredVehicleJourney", {})
            location = journey.get("VehicleLocation") or {}
            call = journey.get("MonitoredCall") or {}
            framed_ref = journey.get("FramedVehicleJourneyRef") or {}

            yield {
                # day files span 24 hourly folders, so keep the hour: "07/00.br"
                "snapshot_file": "/".join(snapshot_url.rsplit("/", 2)[-2:]),
                "response_timestamp": response_timestamp,
                "recorded_at": visit.get("RecordedAtTime"),
                "vehicle_ref": journey.get("VehicleRef"),
                "operator_ref": journey.get("OperatorRef"),
                "line_ref": journey.get("LineRef"),
                "dated_vehicle_journey_ref": framed_ref.get("DatedVehicleJourneyRef"),
                "latitude": pd.to_numeric(location.get("Latitude"), errors="coerce"),
                "longitude": pd.to_numeric(location.get("Longitude"), errors="coerce"),
                "bearing": pd.to_numeric(journey.get("Bearing"), errors="coerce"),
                "velocity": pd.to_numeric(journey.get("Velocity"), errors="coerce"),
                "stop_point_ref": call.get("StopPointRef"),
                "distance_from_stop": pd.to_numeric(
                    call.get("DistanceFromStop"), errors="coerce"
                ),
            }


def fetch_hour(session: requests.Session, hour_url: str) -> list[dict]:
    """Download and parse every snapshot in one hour directory."""
    if not hour_url.endswith("/"):
        hour_url += "/"

    file_urls = sorted(
        url for url in list_links(session, hour_url) if url.endswith(".br")
    )

    rows = []
    for url in file_urls:
        response = session.get(url, timeout=60)
        response.raise_for_status()
        feed = json.loads(brotli.decompress(response.content))
        rows.extend(parse_snapshot(feed, url))
    return rows


def process_day(day: date) -> str | None:
    """Download every snapshot for `day` and upload one Parquet file to S3.

    Returns:
        The uploaded object name, or None if the day was already loaded / empty
    """
    object_name = f"transit_{day:%Y-%m-%d}.parquet"

    try:
        S3.stat_object(BUCKET_NAME, object_name)
        print(f"Already loaded s3://{BUCKET_NAME}/{object_name}; skipping")
        return None
    except S3Error as error:
        if error.code != "NoSuchKey":
            raise

    day_url = f"{BASE_URL}/{day:%Y/%m/%d}/"

    frames = []
    with make_session() as session:
        # Day directory contains hour directories
        hour_urls = sorted(
            url
            for url in list_links(session, day_url)
            if url.rstrip("/").rsplit("/", 1)[-1].isdigit()
        )

        for hour_url in tqdm(hour_urls, desc=day.isoformat()):
            rows = fetch_hour(session, hour_url)
            if rows:
                frames.append(pd.DataFrame(rows))

    if not frames:
        print(f"No rows for {day}; skipping")
        return None

    df = pd.concat(frames, ignore_index=True)
    # Successive snapshots re-report the same visit, so drop rows that differ
    # only by which snapshot file carried them.
    df = df.drop_duplicates(
        subset=[
            column
            for column in df.columns
            if column not in ("snapshot_file", "response_timestamp")
        ]
    )
    for column in ("recorded_at", "response_timestamp"):
        df[column] = pd.to_datetime(df[column], utc=True, format="ISO8601")
    df = df.sort_values(
        ["vehicle_ref", "recorded_at"], kind="stable", na_position="last"
    )

    with NamedTemporaryFile(suffix=".parquet") as tmp:
        df.to_parquet(tmp.name, index=False)
        S3.fput_object(
            BUCKET_NAME,
            object_name,
            tmp.name,
            content_type="application/vnd.apache.parquet",
        )

    print(f"Uploaded {len(df):,} rows to s3://{BUCKET_NAME}/{object_name}")
    return object_name


def main():
    for days_ago in range(8, 0, -1):
        process_day(date.today() - timedelta(days=days_ago))


if __name__ == "__main__":
    main()
