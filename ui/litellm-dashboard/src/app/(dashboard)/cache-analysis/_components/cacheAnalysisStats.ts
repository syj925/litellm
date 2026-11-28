import type { DailyActivityMetadata } from "@/components/UsagePage/dailyActivityApi";

export interface CacheAnalysisStats {
  readonly cachedInputTokens: number;
  readonly cachedShare: number | null;
  readonly estimatedSavings: number;
}

export const cacheAnalysisStats = (metadata: DailyActivityMetadata): CacheAnalysisStats => ({
  cachedInputTokens: metadata.total_cache_read_input_tokens,
  cachedShare:
    metadata.total_prompt_tokens > 0 ? metadata.total_cache_read_input_tokens / metadata.total_prompt_tokens : null,
  estimatedSavings: metadata.total_prompt_caching_savings_spend,
});
