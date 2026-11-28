SET LOCAL lock_timeout = '10s';

-- AlterTable
ALTER TABLE "LiteLLM_RateLimitTierTable" ADD COLUMN IF NOT EXISTS "min_lifetime_spend" DOUBLE PRECISION;

-- AlterTable
ALTER TABLE "LiteLLM_OrganizationTable" ADD COLUMN IF NOT EXISTS "rate_limit_overrides" JSONB;
