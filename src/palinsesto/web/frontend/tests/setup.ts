import "@testing-library/jest-dom/vitest";

// jsdom has no matchMedia; the header asks it whether the system is dark.
window.matchMedia ??= (query: string) =>
  ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }) as never;
