import json
from datetime import date
from html.parser import HTMLParser
from io import BytesIO
from urllib.parse import urljoin

import brotli
import pandas as pd
import requests
from minio import Minio
from tqdm import tqdm

BASE_URL = "https://open-bus-siri-requester.hasadna.org.il"
MINIO_CLIENT = Minio(
    "localhost:9000", access_key="minioadmin", secret_key="minioadmin", secure=False
)
BUCKET_NAME = "databus"


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.hrefs.append(href)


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
                "snapshot_file": snapshot_url.rsplit("/", 1)[-1],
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


def process_hour(hour_url: str, day: date, hour: int, session: requests.Session) -> str:
    """Download and process all snapshots for one hour into a Parquet file and upload to MinIO.

    Args:
        hour_url: Full URL to the hour directory
        day: The date being processed
        hour: The hour number (0-23)
        session: Requests session for HTTP calls

    Returns:
        The MinIO object name of the uploaded Parquet file
    """
    # Ensure bucket exists
    if not MINIO_CLIENT.bucket_exists(BUCKET_NAME):
        MINIO_CLIENT.make_bucket(BUCKET_NAME)

    # Get all .br files for this hour
    if not hour_url.endswith("/"):
        hour_url += "/"

    file_urls = sorted(
        url for url in list_links(session, hour_url) if url.endswith(".br")
    )

    rows = []
    for url in file_urls:
        response = session.get(url, headers={"Accept-Encoding": "identity"}, timeout=60)
        response.raise_for_status()
        feed = json.loads(brotli.decompress(response.content))
        rows.extend(parse_snapshot(feed, url))

    df = pd.DataFrame(rows)

    if not rows:
        print(f"No rows for {day} {hour}:00; skipping")
        return None

    df = df.sort_values(
        ["vehicle_ref", "recorded_at"], kind="stable", na_position="last"
    )

    # Create object name with hour
    object_name = f"transit_{day:%Y-%m-%d}_{hour:02d}.parquet"

    # Write to BytesIO instead of disk
    parquet_buffer = BytesIO()
    df.to_parquet(parquet_buffer, index=False)
    parquet_buffer.seek(0)

    # Upload to MinIO
    MINIO_CLIENT.put_object(
        BUCKET_NAME,
        object_name,
        parquet_buffer,
        length=parquet_buffer.getbuffer().nbytes,
        content_type="application/octet-stream",
    )

    print(f"Uploaded {len(df):,} rows to s3://{BUCKET_NAME}/{object_name}")
    return object_name


def process_day(day: date) -> list[str]:
    """Download and process all snapshots for `day`, creating one Parquet file per hour and uploading to MinIO.

    Args:
        day: The date to process

    Returns:
        List of MinIO object names that were uploaded
    """
    if not isinstance(day, date):
        raise TypeError("day must be a datetime.date object")

    day_path = day.strftime("%Y/%m/%d")
    day_url = f"{BASE_URL}/{day_path}/"

    object_names = []
    with requests.Session() as session:
        # Day directory contains hour directories
        hour_urls = sorted(
            url
            for url in list_links(session, day_url)
            if url.rstrip("/").rsplit("/", 1)[-1].isdigit()
        )

        for hour_url in tqdm(hour_urls, desc=day.isoformat()):
            hour_str = hour_url.rstrip("/").rsplit("/", 1)[-1]
            hour = int(hour_str)
            object_name = process_hour(hour_url, day, hour, session)
            object_names.append(object_name)

    return object_names


def main():

    # Ensure bucket exists
    if not MINIO_CLIENT.bucket_exists(BUCKET_NAME):
        MINIO_CLIENT.make_bucket(BUCKET_NAME)

        policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"AWS": "*"},
                    "Action": ["s3:GetObject", "s3:ListBucket"],
                    "Resource": [
                        f"arn:aws:s3:::{BUCKET_NAME}/*",
                        f"arn:aws:s3:::{BUCKET_NAME}",
                    ],
                }
            ],
        }

        MINIO_CLIENT.set_bucket_policy(BUCKET_NAME, json.dumps(policy))

    for day in pd.date_range(end=date.today(), periods=8, inclusive="left"):
        process_day(day)


if __name__ == "__main__":
    main()
