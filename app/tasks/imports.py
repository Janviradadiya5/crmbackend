import uuid
import logging
import csv
import io
import json
from datetime import datetime
from sqlalchemy import select
from app.db.session import AsyncSessionLocal
from app.models.import_job import ImportJob
from app.models.lead import Lead
from app.models.customer import Customer
from app.models.company import Company
from app.db.repository import GenericRepository
from app.core.config import settings
from minio import Minio
from minio.error import S3Error
from .broker import broker

try:
    import openpyxl
    OPENPYXL_AVAILABLE = True
except ImportError:
    OPENPYXL_AVAILABLE = False

logger = logging.getLogger(__name__)

minio_client = Minio(
    settings.MINIO_ENDPOINT,
    access_key=settings.MINIO_ACCESS_KEY,
    secret_key=settings.MINIO_SECRET_KEY,
    secure=settings.MINIO_SECURE
)

@broker.task(task_name="process_import_task")
async def process_import_task(job_id: str, tenant_id: str, user_id: str):
    """TaskIQ broker task wrapper — delegates to the direct implementation."""
    await process_import_task_direct(job_id, tenant_id, user_id)


async def process_import_task_direct(job_id: str, tenant_id: str, user_id: str):
    """
    Background worker to parse CSV/Excel from MinIO and import data.
    Supports field mapping and duplicate handling strategies.
    """
    async with AsyncSessionLocal() as db:
        job_uuid = uuid.UUID(job_id)
        tenant_uuid = uuid.UUID(tenant_id)
        user_uuid = uuid.UUID(user_id)
        
        # Fetch Job
        stmt = select(ImportJob).where(
            ImportJob.id == job_uuid,
            ImportJob.tenant_id == tenant_uuid
        )
        result = await db.execute(stmt)
        job = result.scalars().first()
        
        if not job:
            logger.error(f"ImportJob {job_id} not found.")
            return
            
        try:
            job.status = "Processing"
            await db.commit()
            
            # Download file from MinIO and parse based on extension
            try:
                data = minio_client.get_object("crm-uploads", job.storage_path)
                file_content = data.read()
                
                # Determine file type and parse accordingly
                file_ext = job.file_name.lower().split('.')[-1] if '.' in job.file_name else ''
                
                if file_ext == 'xlsx' and OPENPYXL_AVAILABLE:
                    # Parse Excel file
                    workbook = openpyxl.load_workbook(io.BytesIO(file_content))
                    sheet = workbook.active
                    headers = [cell.value for cell in sheet[1]]
                    records = []
                    for row in sheet.iter_rows(min_row=2, values_only=True):
                        if any(row):  # Skip empty rows
                            records.append(dict(zip(headers, row)))
                elif file_ext == 'csv':
                    # Parse CSV file
                    csv_content = file_content.decode('utf-8')
                    csv_reader = csv.DictReader(io.StringIO(csv_content))
                    records = list(csv_reader)
                else:
                    raise ValueError(f"Unsupported file format: {file_ext}")
                    
            except S3Error as e:
                logger.error(f"Failed to download file from MinIO: {e}")
                job.status = "Failed"
                job.error_log = [{"error": "Failed to download file from storage", "details": str(e)}]
                await db.commit()
                return
            except Exception as e:
                logger.error(f"Failed to parse file: {e}")
                job.status = "Failed"
                job.error_log = [{"error": "Failed to parse file", "details": str(e)}]
                await db.commit()
                return
            
            success_count = 0
            error_count = 0
            errors = []
            
            job.total_rows = len(records)
            
            for index, row in enumerate(records):
                try:
                    # Apply field mapping if configured
                    mapped_row = row.copy()
                    if job.field_mapping:
                        mapped_row = {job.field_mapping.get(k, k): v for k, v in row.items()}
                    
                    if job.module == "leads":
                        lead_repo = GenericRepository(Lead)
                        
                        # Check for duplicates based on email
                        email = mapped_row.get("email")
                        if email and job.duplicate_strategy == "skip":
                            existing = await lead_repo.exists(db, tenant_id=tenant_uuid, filters={"email": email})
                            if existing:
                                logger.info(f"Skipping duplicate lead with email {email}")
                                continue
                        
                        # If update strategy, update existing record
                        if email and job.duplicate_strategy == "update":
                            existing_lead = await db.execute(
                                select(Lead).where(
                                    Lead.tenant_id == tenant_uuid,
                                    Lead.email == email,
                                    Lead.is_deleted == False
                                )
                            )
                            lead = existing_lead.scalar_one_or_none()
                            if lead:
                                await lead_repo.update(
                                    db,
                                    id=lead.id,
                                    tenant_id=tenant_uuid,
                                    obj_in={
                                        "first_name": mapped_row.get("first_name", ""),
                                        "last_name": mapped_row.get("last_name", ""),
                                        "phone": mapped_row.get("phone"),
                                        "status": mapped_row.get("status", "New"),
                                        "source": mapped_row.get("source", "Import"),
                                    },
                                    updated_by=user_uuid,
                                    skip_version_check=True,
                                )
                                success_count += 1
                                continue
                        
                        # Create new lead
                        await lead_repo.create(
                            db,
                            obj_in={
                                "first_name": mapped_row.get("first_name", ""),
                                "last_name": mapped_row.get("last_name", ""),
                                "email": mapped_row.get("email", ""),
                                "phone": mapped_row.get("phone"),
                                "status": mapped_row.get("status", "New"),
                                "source": mapped_row.get("source", "Import"),
                            },
                            tenant_id=tenant_uuid,
                            created_by=user_uuid,
                        )
                        success_count += 1
                    elif job.module == "customers":
                        customer_repo = GenericRepository(Customer)
                        
                        # Check for duplicates based on email
                        email = mapped_row.get("email")
                        if email and job.duplicate_strategy == "skip":
                            existing = await customer_repo.exists(db, tenant_id=tenant_uuid, filters={"email": email})
                            if existing:
                                logger.info(f"Skipping duplicate customer with email {email}")
                                continue
                        
                        # If update strategy, update existing record
                        if email and job.duplicate_strategy == "update":
                            existing_customer = await db.execute(
                                select(Customer).where(
                                    Customer.tenant_id == tenant_uuid,
                                    Customer.email == email,
                                    Customer.is_deleted == False
                                )
                            )
                            customer = existing_customer.scalar_one_or_none()
                            if customer:
                                await customer_repo.update(
                                    db,
                                    id=customer.id,
                                    tenant_id=tenant_uuid,
                                    obj_in={
                                        "first_name": mapped_row.get("first_name") or mapped_row.get("name", ""),
                                        "last_name": mapped_row.get("last_name", ""),
                                        "phone": mapped_row.get("phone"),
                                    },
                                    updated_by=user_uuid,
                                    skip_version_check=True,
                                )
                                success_count += 1
                                continue
                        
                        # Create new customer
                        await customer_repo.create(
                            db,
                            obj_in={
                                "first_name": mapped_row.get("first_name") or mapped_row.get("name", ""),
                                "last_name": mapped_row.get("last_name", ""),
                                "email": mapped_row.get("email", ""),
                                "phone": mapped_row.get("phone"),
                            },
                            tenant_id=tenant_uuid,
                            created_by=user_uuid,
                        )
                        success_count += 1
                    elif job.module == "companies":
                        company_repo = GenericRepository(Company)
                        
                        # Check for duplicates based on name
                        name = mapped_row.get("name")
                        if name and job.duplicate_strategy == "skip":
                            existing = await company_repo.exists(db, tenant_id=tenant_uuid, filters={"name": name})
                            if existing:
                                logger.info(f"Skipping duplicate company with name {name}")
                                continue
                        
                        # If update strategy, update existing record
                        if name and job.duplicate_strategy == "update":
                            existing_company = await db.execute(
                                select(Company).where(
                                    Company.tenant_id == tenant_uuid,
                                    Company.name == name,
                                    Company.is_deleted == False
                                )
                            )
                            company = existing_company.scalar_one_or_none()
                            if company:
                                await company_repo.update(
                                    db,
                                    id=company.id,
                                    tenant_id=tenant_uuid,
                                    obj_in={
                                        "industry": mapped_row.get("industry"),
                                        "website": mapped_row.get("website"),
                                    },
                                    updated_by=user_uuid,
                                    skip_version_check=True,
                                )
                                success_count += 1
                                continue
                        
                        # Create new company
                        await company_repo.create(
                            db,
                            obj_in={
                                "name": mapped_row.get("name", ""),
                                "industry": mapped_row.get("industry"),
                                "website": mapped_row.get("website"),
                            },
                            tenant_id=tenant_uuid,
                            created_by=user_uuid,
                        )
                        success_count += 1
                    else:
                        raise ValueError(f"Unsupported module: {job.module}")
                    
                except Exception as e:
                    error_count += 1
                    errors.append({"row": index + 1, "error": str(e)})
                    logger.warning(f"Error importing row {index + 1}: {e}")
                    
                job.processed_rows += 1
                
            job.successful_rows = success_count
            job.failed_rows = error_count
            job.error_log = errors
            job.status = "Completed" if error_count == 0 else "Partial"
            await db.commit()
            
            logger.info(f"Import job {job_id} completed: {success_count} successful, {error_count} failed")
            
        except Exception as e:
            logger.error(f"Error processing import job {job_id}: {str(e)}", exc_info=True)
            job.status = "Failed"
            job.error_log = [{"error": "Fatal system error", "details": str(e)}]
            await db.commit()
