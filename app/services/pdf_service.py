"""
PDF Service — Centralized PDF generation via Gotenberg and MinIO.

This service extracts the duplicated PDF generation logic from
invoice_service.py and quotation_service.py into a single reusable module.
"""
import uuid
import logging
import io
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings

logger = logging.getLogger(__name__)


async def generate_pdf_from_html(
    html: str,
    bucket: str,
    object_name: str,
    tenant_id: uuid.UUID,
) -> str:
    """
    Generate a PDF from HTML using Gotenberg and upload to MinIO.
    Returns a presigned download URL (valid for 1 hour).
    
    Args:
        html: HTML content to convert to PDF
        bucket: MinIO bucket name
        object_name: Object key within the bucket
        tenant_id: Tenant ID for scoping
    
    Returns:
        Presigned URL for downloading the PDF
    
    Raises:
        HTTPException: If PDF generation or upload fails
    """
    import httpx
    from app.core.minio_client import get_minio_internal, get_minio_presign, ensure_bucket, rewrite_to_public_url

    gotenberg_url = settings.GOTENBERG_URL

    # POST to Gotenberg for PDF generation
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{gotenberg_url}/forms/chromium/convert/html",
            files={"files": ("index.html", html.encode(), "text/html")},
        )
        if response.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"PDF generation failed (Gotenberg returned {response.status_code}).",
            )
        pdf_bytes = response.content

    # Step 1: Upload to MinIO using the INTERNAL client (backend → minio:9000)
    internal = get_minio_internal()
    ensure_bucket(internal, bucket)
    internal.put_object(
        bucket,
        object_name,
        data=io.BytesIO(pdf_bytes),
        length=len(pdf_bytes),
        content_type="application/pdf",
    )

    # Step 2: Generate presigned GET URL using the PUBLIC client so the
    # HMAC signature is computed for the hostname the browser will use.
    # Region is set explicitly on the client so no live network call is made.
    import datetime as _dt
    presign_client = get_minio_presign()
    presigned_url = presign_client.presigned_get_object(
        bucket, object_name, expires=_dt.timedelta(hours=1)
    )

    logger.info(f"PDF generated and uploaded to {bucket}/{object_name}")
    logger.info(f"Presigned URL (public): {presigned_url}")

    return presigned_url

    # Generate presigned GET URL with the internal client (region discovery works),
    # then rewrite the host to the public endpoint so browsers can open it.
    import datetime as _dt
    raw_url = minio_client.presigned_get_object(
        bucket, object_name, expires=_dt.timedelta(hours=1)
    )
    presigned_url = rewrite_to_public_url(raw_url)

    logger.info(f"PDF generated and uploaded to {bucket}/{object_name}")
    logger.info(f"Presigned URL (public): {presigned_url}")

    return presigned_url


def build_invoice_html(
    invoice_number: str,
    status: str,
    due_date: str | None,
    rows: str,
    subtotal: float,
    discount_amount: float,
    tax_amount: float,
    total_amount: float,
    amount_paid: float,
    currency: str = 'USD',
) -> str:
    """
    Build HTML template for invoice PDF.
    
    Args:
        invoice_number: Invoice number
        status: Invoice status
        due_date: Due date string or None
        rows: HTML table rows for line items
        subtotal: Subtotal amount
        discount_amount: Discount amount
        tax_amount: Tax amount
        total_amount: Total amount
        amount_paid: Amount paid
        currency: Currency code (default: USD)
    
    Returns:
        HTML string
    """
    currency_symbols = {
        'USD': '$',
        'EUR': '€',
        'GBP': '£',
        'INR': '₹',
        'AUD': 'A$',
        'CAD': 'C$',
    }
    currency_symbol = currency_symbols.get(currency, '$')
    
    balance_due = total_amount - amount_paid
    return f"""<!DOCTYPE html>
<html>
<head><style>
  body {{ font-family: Arial, sans-serif; padding: 40px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 20px; }}
  th, td {{ border: 1px solid #ccc; padding: 8px; text-align: left; }}
  th {{ background: #f4f4f4; }}
  .total {{ text-align: right; margin-top: 10px; font-weight: bold; }}
</style></head>
<body>
  <h1>Invoice {invoice_number}</h1>
  <p><strong>Status:</strong> {status}</p>
  <p><strong>Due Date:</strong> {due_date or 'N/A'}</p>
  <table>
    <thead><tr><th>Item</th><th>Qty</th><th>Unit Price</th><th>Total</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
  <div class="total">
    <p>Subtotal: {currency_symbol}{subtotal}</p>
    <p>Discount: -{currency_symbol}{discount_amount}</p>
    <p>Tax: {currency_symbol}{tax_amount}</p>
    <p>Grand Total: {currency_symbol}{total_amount}</p>
    <p>Amount Paid: {currency_symbol}{amount_paid}</p>
    <p>Balance Due: {currency_symbol}{balance_due}</p>
  </div>
</body>
</html>"""


def build_quotation_html(
    quote_number: str,
    status: str,
    valid_until: str | None,
    rows: str,
    subtotal: float,
    discount_amount: float,
    tax_amount: float,
    total_amount: float,
    currency: str = 'USD',
) -> str:
    """
    Build HTML template for quotation PDF.
    
    Args:
        quote_number: Quotation number
        status: Quotation status
        valid_until: Valid until date string or None
        rows: HTML table rows for line items
        subtotal: Subtotal amount
        discount_amount: Discount amount
        tax_amount: Tax amount
        total_amount: Total amount
        currency: Currency code (default: USD)
    
    Returns:
        HTML string
    """
    currency_symbols = {
        'USD': '$',
        'EUR': '€',
        'GBP': '£',
        'INR': '₹',
        'AUD': 'A$',
        'CAD': 'C$',
    }
    currency_symbol = currency_symbols.get(currency, '$')
    
    return f"""<!DOCTYPE html>
<html>
<head><style>
  body {{ font-family: Arial, sans-serif; padding: 40px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 20px; }}
  th, td {{ border: 1px solid #ccc; padding: 8px; text-align: left; }}
  th {{ background: #f4f4f4; }}
  .total {{ text-align: right; margin-top: 10px; font-weight: bold; }}
</style></head>
<body>
  <h1>Quotation {quote_number}</h1>
  <p><strong>Status:</strong> {status}</p>
  <p><strong>Valid Until:</strong> {valid_until or 'N/A'}</p>
  <table>
    <thead><tr><th>Item</th><th>Qty</th><th>Unit Price</th><th>Total</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
  <div class="total">
    <p>Subtotal: {currency_symbol}{subtotal}</p>
    <p>Discount: -{currency_symbol}{discount_amount}</p>
    <p>Tax: {currency_symbol}{tax_amount}</p>
    <p>Grand Total: {currency_symbol}{total_amount}</p>
  </div>
</body>
</html>"""
