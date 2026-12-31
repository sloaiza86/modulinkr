export type ReviewFieldSpec = {
  label: string;
  type: string;
  required?: boolean;
  min?: string;
  max?: string;
  step?: string;
};
export type ReviewValidationCopy = {
  required: string;
  number: string;
  range: string;
  min: string;
  max: string;
  step: string;
};

export function validateReviewFields(
  values: Record<string, string | boolean>,
  fields: Record<string, ReviewFieldSpec>,
  names: string[],
  messages: ReviewValidationCopy,
): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const name of names) {
    const field = fields[name];
    if (!field || field.type === "checkbox") continue;
    const value = String(values[name] ?? "").trim();
    if (!value) {
      if (field.required) errors[name] = messages.required;
      continue;
    }
    if (field.type !== "number") continue;
    const number = Number(value),
      min = field.min === undefined ? undefined : Number(field.min),
      max = field.max === undefined ? undefined : Number(field.max);
    if (!Number.isFinite(number)) {
      errors[name] = messages.number;
      continue;
    }
    if (
      (min !== undefined && number < min) ||
      (max !== undefined && number > max)
    ) {
      errors[name] =
        min !== undefined && max !== undefined
          ? messages.range
              .replace("{min}", String(min))
              .replace("{max}", String(max))
          : min !== undefined
            ? messages.min.replace("{min}", String(min))
            : messages.max.replace("{max}", String(max));
      continue;
    }
    const step = field.step === "any" ? 0 : Number(field.step ?? 1);
    const ticks = (number - (min ?? 0)) / step;
    if (step > 0 && Math.abs(ticks - Math.round(ticks)) > 1e-7)
      errors[name] = messages.step.replace("{step}", String(step));
  }
  return errors;
}
