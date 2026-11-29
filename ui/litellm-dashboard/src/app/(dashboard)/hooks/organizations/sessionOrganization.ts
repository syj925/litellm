export const sessionOrganization = <T>(organizations: readonly T[] | undefined): T | null => {
  const [only, ...rest] = organizations ?? [];
  return only !== undefined && rest.length === 0 ? only : null;
};
