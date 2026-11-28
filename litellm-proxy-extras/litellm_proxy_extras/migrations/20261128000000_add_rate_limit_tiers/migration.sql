SET LOCAL lock_timeout = '10s';

-- CreateTable
CREATE TABLE IF NOT EXISTS "LiteLLM_RateLimitTierTable" (
    "tier_id" TEXT NOT NULL,
    "tier_alias" TEXT,
    "description" TEXT,
    "model_limits" JSONB NOT NULL DEFAULT '{}',
    "default_limits" JSONB,
    "created_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "created_by" TEXT NOT NULL,
    "updated_at" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updated_by" TEXT NOT NULL,

    CONSTRAINT "LiteLLM_RateLimitTierTable_pkey" PRIMARY KEY ("tier_id")
);

-- AlterTable
ALTER TABLE "LiteLLM_OrganizationTable" ADD COLUMN IF NOT EXISTS "tier_id" TEXT;

-- AddForeignKey
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'LiteLLM_OrganizationTable_tier_id_fkey') THEN
        ALTER TABLE "LiteLLM_OrganizationTable" ADD CONSTRAINT "LiteLLM_OrganizationTable_tier_id_fkey" FOREIGN KEY ("tier_id") REFERENCES "LiteLLM_RateLimitTierTable"("tier_id") ON DELETE SET NULL ON UPDATE CASCADE;
    END IF;
END $$;
