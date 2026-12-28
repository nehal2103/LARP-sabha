import { Easing } from "remotion";

/** Colors copied from frontend/style.css. Red, green and yellow are for small status icons only. */
export const light = { page: "#f6f6f4", surface: "#ffffff", ink: "#111111", muted: "#666664", fill: "#ebebe8", strong: "#deded9", onInk: "#ffffff", green: "#1d8748", yellow: "#b07d00", red: "#c8322b" };
export const dark: typeof light = { page: "#0f0f0f", surface: "#1a1a1a", ink: "#f5f5f3", muted: "#a3a3a0", fill: "#2a2a2a", strong: "#3a3a3a", onInk: "#111111", green: "#4fbd7f", yellow: "#e3b63f", red: "#f0716a" };

export const font = '"Segoe UI Variable Display", "Segoe UI", system-ui, sans-serif';

/** Settles without overshoot, like the app's own motion. */
export const settle = Easing.bezier(0.22, 1, 0.36, 1);
/** For long camera moves: gentle at both ends. */
export const glide = Easing.bezier(0.45, 0, 0.2, 1);

/** The free area for each scene's visual, between the headline and the captions. */
export const stage = { left: 120, top: 236, width: 1680, height: 640 };
