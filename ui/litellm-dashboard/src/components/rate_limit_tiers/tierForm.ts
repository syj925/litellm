import type {
  NewRateLimitTierBody,
  RateLimitTier,
  TierModelLimit,
} from "@/app/(dashboard)/hooks/rateLimitTiers/useRateLimitTiers";

import { TIER_METRICS, type TierMetric } from "./rateLimitDisplay";

export type LimitInputs = Readonly<Record<TierMetric, string>>;

export interface ModelLimitRow {
  readonly model: string;
  readonly limits: LimitInputs;
}

export interface TierFormValues {
  readonly tierId: string;
  readonly alias: string;
  readonly description: string;
  readonly rows: readonly ModelLimitRow[];
  readonly defaults: LimitInputs;
}

export type TierFormResult =
  | { readonly kind: "valid"; readonly body: NewRateLimitTierBody }
  | { readonly kind: "invalid"; readonly error: string };

const TIER_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;

export const EMPTY_LIMITS: LimitInputs = { rpm: "", itpm: "", otpm: "" };

export const emptyTierFormValues: TierFormValues = {
  tierId: "",
  alias: "",
  description: "",
  rows: [{ model: "", limits: EMPTY_LIMITS }],
  defaults: EMPTY_LIMITS,
};

const toInputs = (limit: TierModelLimit | null | undefined): LimitInputs => ({
  rpm: limit?.rpm == null ? "" : String(limit.rpm),
  itpm: limit?.itpm == null ? "" : String(limit.itpm),
  otpm: limit?.otpm == null ? "" : String(limit.otpm),
});

export const tierToFormValues = (tier: RateLimitTier): TierFormValues => ({
  tierId: tier.tier_id,
  alias: tier.tier_alias ?? "",
  description: tier.description ?? "",
  rows: Object.entries(tier.model_limits ?? {}).map(([model, limit]) => ({ model, limits: toInputs(limit) })),
  defaults: toInputs(tier.default_limits),
});

export type ParsedLimit = { readonly kind: "ok"; readonly limit: TierModelLimit | null } | { readonly kind: "bad" };

export const parseLimits = (inputs: LimitInputs): ParsedLimit => {
  const entries = TIER_METRICS.map((metric) => [metric, inputs[metric].trim()] as const).filter(
    ([, raw]) => raw !== "",
  );
  if (entries.some(([, raw]) => !/^[1-9][0-9]*$/.test(raw))) return { kind: "bad" };
  if (entries.length === 0) return { kind: "ok", limit: null };
  return { kind: "ok", limit: Object.fromEntries(entries.map(([metric, raw]) => [metric, Number(raw)])) };
};

export const buildTierBody = (values: TierFormValues): TierFormResult => {
  const tierId = values.tierId.trim();
  if (!TIER_ID_PATTERN.test(tierId)) {
    return {
      kind: "invalid",
      error: "Tier ID must start with a letter or digit and use only letters, digits, '.', '_' or '-'",
    };
  }
  const rows = values.rows.filter((row) => row.model.trim() !== "" || parseLimits(row.limits).kind === "bad");
  const models = rows.map((row) => row.model.trim());
  if (models.some((model) => model === "")) {
    return { kind: "invalid", error: "Every row with limits needs a model name" };
  }
  const duplicate = models.find((model, index) => models.indexOf(model) !== index);
  if (duplicate !== undefined) {
    return { kind: "invalid", error: `${duplicate} is listed more than once` };
  }
  const parsedRows = rows.map((row) => ({ model: row.model.trim(), parsed: parseLimits(row.limits) }));
  const defaults = parseLimits(values.defaults);
  if (defaults.kind === "bad" || parsedRows.some((row) => row.parsed.kind === "bad")) {
    return { kind: "invalid", error: "Limits must be whole numbers greater than zero" };
  }
  const modelLimits = Object.fromEntries(
    parsedRows.flatMap(({ model, parsed }) =>
      parsed.kind === "ok" && parsed.limit !== null ? [[model, parsed.limit]] : [],
    ),
  );
  return {
    kind: "valid",
    body: {
      tier_id: tierId,
      tier_alias: values.alias.trim() || null,
      description: values.description.trim() || null,
      model_limits: modelLimits,
      default_limits: defaults.limit,
    },
  };
};
