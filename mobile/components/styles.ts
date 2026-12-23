// Shared styles. No fixed heights on text, so every screen stays readable at large font sizes; colours follow the device's light or
// dark setting.
import type { ComponentRef } from "react";
import { StyleSheet, type Text, type View } from "react-native";

/** What a ref holds (for moving the screen reader's focus). */
export type ViewNode = ComponentRef<typeof View>;
export type TextNode = ComponentRef<typeof Text>;

// The design tokens. Colours, type sizes, spacing and radius are written here and nowhere else (test/app4-look.test.ts, which also
// calculates the contrast of every pair used).
export type Palette = {
  bg: string; fg: string; muted: string; card: string; control: string; accent: string; onAccent: string; warn: string;
  disabledBg: string; disabledFg: string;
};

export const LIGHT: Palette = {
  bg: "#ffffff", fg: "#111111", muted: "#52525b", card: "#f4f4f5", control: "#63636b", accent: "#1d4ed8", onAccent: "#ffffff",
  warn: "#fef3c7", disabledBg: "#e4e4e7", disabledFg: "#52525b",
};
export const DARK: Palette = {
  bg: "#0b0b0c", fg: "#f4f4f5", muted: "#a1a1aa", card: "#18181b", control: "#8b8b93", accent: "#93c5fd", onAccent: "#0b0b0c",
  warn: "#422006", disabledBg: "#27272a", disabledFg: "#a1a1aa",
};

const SPACE = { xs: 2, s: 6, m: 12, l: 16 } as const;
const TYPE = { title: 24, heading: 19, body: 16, small: 14 } as const;
const LINE = { body: 22, small: 20 } as const;
const RADIUS = { s: 6, m: 8 } as const;

export const s = StyleSheet.create({
  screen: { flex: 1 },
  hidden: { display: "none" },
  content: { padding: SPACE.l, gap: SPACE.m },
  stack: { gap: SPACE.m },
  tight: { gap: SPACE.xs },
  field: { gap: SPACE.s },
  h1: { fontSize: TYPE.title, fontWeight: "700" },
  h2: { fontSize: TYPE.heading, fontWeight: "700" },
  body: { fontSize: TYPE.body, lineHeight: LINE.body },
  strong: { fontWeight: "700" },
  small: { fontSize: TYPE.small, lineHeight: LINE.small },
  card: { borderWidth: 1, borderRadius: RADIUS.m, padding: SPACE.m, gap: SPACE.s },
  row: { flexDirection: "row", flexWrap: "wrap", gap: SPACE.s },
  tabBar: { flexDirection: "row", flexWrap: "wrap", gap: SPACE.s, padding: SPACE.m, borderBottomWidth: 1 },
  input: { borderWidth: 1, borderRadius: RADIUS.s, paddingHorizontal: SPACE.m, paddingVertical: SPACE.s, fontSize: TYPE.body, minHeight: 48 },
  button: { borderWidth: 1, borderRadius: RADIUS.s, paddingHorizontal: SPACE.l, paddingVertical: SPACE.m, minHeight: 48, minWidth: 48, justifyContent: "center", alignItems: "center" },
  tab: { borderWidth: 1, borderRadius: RADIUS.s, paddingHorizontal: SPACE.l, paddingVertical: SPACE.m, minHeight: 48, minWidth: 48, justifyContent: "center", alignItems: "center" },
  cover: { position: "absolute", top: 0, right: 0, bottom: 0, left: 0, justifyContent: "center", alignItems: "center", padding: SPACE.l },
  buttonText: { fontSize: TYPE.body, fontWeight: "600" },
  banner: { borderRadius: RADIUS.s, padding: SPACE.m },
  disclaimer: { fontSize: TYPE.small, lineHeight: LINE.small, fontStyle: "italic" },
});
