"""
Centralised MinIO client factory.

Two clients are used:

1. get_minio_internal()  — initialized with the internal Docker hostname
   (MINIO_ENDPOINT = minio:9000). Used for server-side operations where the
   backend container talks directly to MinIO: bucket_exists, put_object, etc.

2. get_minio_presign()   — initialized with the PUBLIC hostname
   (MINIO_PUBLIC_ENDPOINT = http://localhost:9000 in dev, or real CDN domain
   in prod) AND with the region set explicitly so it never makes a live HTTP
   request to discover the region. Used exclusively to generate presigned URLs
   that browsers will open.

Why two clients?

MinIO includes the value of the Host header in the AWS-v4 HMAC signature
(X-Amz-SignedHeaders=host). If the presigned URL is signed for host minio:9000
but the browser sends Host: localhost:9000, MinIO rejects the request with
SignatureDoesNotMatch — even if only the host part is string-replaced
afterwards. The only correct fix is to sign with the public hostname from the
start.

The reason we can't just always use the public client: it would try to do a
live HTTP GET to localhost:9000 (unreachable inside Docker) for region
discovery the first time it sees a bucket. We bypass that by passing the
region explicitly (region='us-east-1'), which tells the SDK to skip the
network lookup.
"""
import logging
from urllib.parse import urlparse

from minio import Minio

from app.core.config import settings

logger = logging.getLogger(__name__)

# MinIO's default region — matches what the server was initialised with
# (the default MinIO deployment uses us-east-1 as its S3-compatible region).
_MINIO_REGION = "us-east-1"


def get_minio_internal() -> Minio:
    """
    Minio client for internal server-side operations.
    Connects to MinIO via the Docker-internal hostname (minio:9000).
    Use this for: bucket_exists, make_bucket, put_object, stat_object.
    """
    return Minio(
        settings.MINIO_ENDPOINT,
        access_key=settings.MINIO_ACCESS_KEY,
        secret_key=settings.MINIO_SECRET_KEY,
        secure=settings.MINIO_SECURE,
        region=_MINIO_REGION,          # skip live region-discovery
    )


def get_minio_presign() -> Minio:
    """
    Minio client used ONLY for generating presigned GET/PUT URLs.

    Initialised with MINIO_PUBLIC_ENDPOINT so the HMAC signature is computed
    for the hostname the browser will actually send in its Host header.
    The region is supplied explicitly to avoid a live HTTP call to the
    (browser-accessible but Docker-internal) public endpoint.

    In dev:  MINIO_PUBLIC_ENDPOINT = http://localhost:9000
    In prod: MINIO_PUBLIC_ENDPOINT = https://storage.yourcompany.com
    """
    public_url = settings.MINIO_PUBLIC_ENDPOINT          # e.g. "http://localhost:9000"
    parsed     = urlparse(public_url)
    endpoint   = parsed.netloc or parsed.path            # "localhost:9000"
    secure     = parsed.scheme == "https"

    return Minio(
        endpoint,
        access_key=settings.MINIO_ACCESS_KEY,
        secret_key=settings.MINIO_SECRET_KEY,
        secure=secure,
        region=_MINIO_REGION,          # skip live region-discovery
    )


# Keep old name for backwards compat with any code that still calls this
get_minio_public = get_minio_presign


def rewrite_to_public_url(presigned_url: str) -> str:
    """
    No-op compatibility shim — now that get_minio_presign() signs with the
    correct public host from the start, no URL rewriting is needed.
    Kept so that any call sites that still call rewrite_to_public_url()
    continue to work without error.
    """
    return presigned_url


def ensure_bucket(client: Minio, bucket: str) -> None:
    """Create bucket if it does not already exist."""
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)
