/** Product identity. Model defaults live in the backend settings, so there is one source for each. */
export const appConfig = {
  name: "AgentROI",
  tagline: "Every agent decision should earn its cost.",
  idea: "Code first, less text.",
  description:
    "AgentROI lets code do the exact work, sends the model only the text that could matter, and checks every answer. It races a strong-model-only agent on the same task.",
  series: "The Sunday Builds",
  seriesLine: "Free AI. Real Problems. Every Sunday.",
  apiUrl: process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000",
} as const;
