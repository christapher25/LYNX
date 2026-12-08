// Shared styles. No fixed heights on text, so every screen stays readable at large font sizes; colours follow the device's light or
// dark setting.
import { StyleSheet } from "react-native";

export type Palette = { bg: string; fg: string; muted: string; card: string; border: string; accent: string; onAccent: string; warn: string };

export const LIGHT: Palette = { bg: "#ffffff", fg: "#111111", muted: "#555555", card: "#f4f4f5", border: "#d4d4d8", accent: "#1d4ed8", onAccent: "#ffffff", warn: "#fef3c7" };
export const DARK: Palette = { bg: "#0b0b0c", fg: "#f4f4f5", muted: "#a1a1aa", card: "#18181b", border: "#3f3f46", accent: "#93c5fd", onAccent: "#0b0b0c", warn: "#422006" };

export const s = StyleSheet.create({
  screen: { flex: 1 },
  content: { padding: 16, gap: 12 },
  h1: { fontSize: 24, fontWeight: "700" },
  h2: { fontSize: 19, fontWeight: "700" },
  body: { fontSize: 16, lineHeight: 22 },
  small: { fontSize: 14, lineHeight: 20 },
  card: { borderWidth: 1, borderRadius: 8, padding: 12, gap: 6 },
  row: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  input: { borderWidth: 1, borderRadius: 6, paddingHorizontal: 10, paddingVertical: 8, fontSize: 16, minHeight: 48 },
  button: { borderRadius: 6, paddingHorizontal: 14, paddingVertical: 10, minHeight: 48, minWidth: 48, justifyContent: "center", alignItems: "center" },
  tab: { borderRadius: 6, paddingHorizontal: 14, paddingVertical: 10, minHeight: 48, minWidth: 48, justifyContent: "center", alignItems: "center" },
  cover: { position: "absolute", top: 0, right: 0, bottom: 0, left: 0, justifyContent: "center", alignItems: "center", padding: 24 },
  buttonText: { fontSize: 16, fontWeight: "600" },
  banner: { borderRadius: 6, padding: 10 },
  disclaimer: { fontSize: 14, lineHeight: 20, fontStyle: "italic" },
});
