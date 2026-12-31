import { createContext } from "react";

export const ReviewValidationContext = createContext<Record<string, string>>(
  {},
);
