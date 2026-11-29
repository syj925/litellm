export interface PasswordPolicy {
  min_length: number;
  require_uppercase: boolean;
  require_lowercase: boolean;
  require_numbers: boolean;
  require_special_characters: boolean;
}

const listInProse = (items: string[]) =>
  items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;

const letterCaseRequirement = ({ require_uppercase, require_lowercase }: PasswordPolicy) => {
  if (require_uppercase && require_lowercase) return ["upper and lower case letters"];
  if (require_uppercase) return ["an uppercase letter"];
  if (require_lowercase) return ["a lowercase letter"];
  return [];
};

export const describePasswordPolicy = (policy: PasswordPolicy) => {
  const requirements = [
    ...letterCaseRequirement(policy),
    ...(policy.require_numbers ? ["a number"] : []),
    ...(policy.require_special_characters ? ["a symbol"] : []),
  ];
  const length = `At least ${policy.min_length} characters`;
  return requirements.length === 0 ? length : `${length}, with ${listInProse(requirements)}`;
};
