// A missing reference is a broken fixture. Never substitute a different sample.
export function requiredSample<T>(value: T | null | undefined): T {
  if (value == null) throw new Error("Missing sample data");
  return value;
}

export function ownValue<T>(
  values: Record<string, T>,
  key: string,
): T | undefined {
  return Object.hasOwn(values, key) ? Reflect.get(values, key) : undefined;
}
