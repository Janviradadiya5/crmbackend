-- Initialize PostgreSQL database with proper password authentication
-- This script runs automatically when the container is first created

-- Ensure the crm_user has the correct password
ALTER USER crm_user WITH PASSWORD 'crm_password';

-- Grant necessary permissions
GRANT ALL PRIVILEGES ON DATABASE crm_db TO crm_user;
