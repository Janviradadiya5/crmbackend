from fastapi import APIRouter
from app.api.v1 import (
    health, auth, users, roles, companies, customers,
    leads, deals, tasks, products, quotations, invoices,
    tickets, reports, automations, audit,
    activities, settings, attachments, notifications,
    search, imports_exports, emails, ws, contacts, invitations,
    automation_history, scheduled_reports, tags,
)

api_router = APIRouter()

# Infrastructure
api_router.include_router(health.router)

# Auth & Users
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(roles.router)
api_router.include_router(invitations.router)

# CRM Core
api_router.include_router(companies.router)
api_router.include_router(contacts.router)
api_router.include_router(customers.router)
api_router.include_router(leads.router)
api_router.include_router(deals.router)
api_router.include_router(tasks.router)
api_router.include_router(activities.router)
api_router.include_router(tags.router)

# Products & Finance
api_router.include_router(products.router)
api_router.include_router(quotations.router)
api_router.include_router(invoices.router)

# Support
api_router.include_router(tickets.router)

# Analytics
api_router.include_router(reports.router)
api_router.include_router(scheduled_reports.router)

# Automation & Background Jobs
api_router.include_router(automations.router)
api_router.include_router(automation_history.router)

# Platform
api_router.include_router(attachments.router)
api_router.include_router(notifications.router)
api_router.include_router(settings.router)
api_router.include_router(audit.router)
api_router.include_router(search.router)
api_router.include_router(imports_exports.router)
api_router.include_router(emails.router)
api_router.include_router(ws.router)

