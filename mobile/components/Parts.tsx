// Building blocks for the three data screens. Everything is shown exactly as the API sent it, in the API's sequence; every card, row
// and the summary carry their disclaimer in full.
import { type ReactNode, useEffect } from "react";
import { AccessibilityInfo, Pressable, Text, View } from "react-native";

import type { FullMeta, Meta, PageModel, SignalView, SummaryView, WatchRowView } from "../lib/views.ts";
import { type Palette, s } from "./styles.ts";

type P = { c: Palette };

export function Button({ label, hint, onPress, c, disabled }: P & { label: string; hint?: string; onPress: () => void; disabled?: boolean }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint={hint}
      accessibilityState={{ disabled: !!disabled }}
      disabled={disabled}
      onPress={onPress}
      style={[s.button, { backgroundColor: disabled ? c.border : c.accent }]}
    >
      <Text style={[s.buttonText, { color: c.onAccent }]}>{label}</Text>
    </Pressable>
  );
}

function Field({ label, value, c }: P & { label: string; value: ReactNode }) {
  return (
    <Text style={[s.body, { color: c.fg }]} accessible>
      <Text style={{ color: c.muted }}>{label}: </Text>
      {value}
    </Text>
  );
}

export function Disclaimer({ text, c }: P & { text: string }) {
  return <Text style={[s.disclaimer, { color: c.muted }]} accessibilityLabel={`Disclaimer: ${text}`}>{text}</Text>;
}

/** Says the text aloud on a screen reader when it appears (iOS has no live regions; Android also gets accessibilityLiveRegion). */
export function useAnnounce(text: string | null): void {
  useEffect(() => {
    if (text) AccessibilityInfo.announceForAccessibility(text);
  }, [text]);
}

export function MessageBlock({ model, c, onSignInAgain }: P & { model: Extract<PageModel, { kind: "message" }>; onSignInAgain: () => void }) {
  useAnnounce(`${model.title}. ${model.text}`);
  return (
    <View style={[s.card, { borderColor: c.border, backgroundColor: c.card }]} accessibilityRole="alert" accessibilityLiveRegion="assertive">
      <Text style={[s.h2, { color: c.fg }]} accessibilityRole="header">{model.title}</Text>
      <Text style={[s.body, { color: c.fg }]}>{model.text}</Text>
      {model.signInAgain ? <Button c={c} label="Sign in again" hint="Signs out and opens the sign-in screen" onPress={onSignInAgain} /> : null}
    </View>
  );
}

export function StaleBanner({ stale, decisionDate, c }: P & { stale: boolean; decisionDate: string }) {
  if (!stale) return null;
  return (
    <View style={[s.banner, { backgroundColor: c.warn }]} accessibilityRole="alert" accessibilityLiveRegion="polite">
      <Text style={[s.body, { color: c.fg }]}>
        These signals are stale: they are from the decision date {decisionDate} and have not been updated since.
      </Text>
    </View>
  );
}

export function MetaBlock({ meta, c }: P & { meta: Meta | FullMeta }) {
  const full = "modelVersion" in meta ? meta : null;
  return (
    <View style={{ gap: 2 }}>
      <Field c={c} label="Decision date" value={meta.decisionDate} />
      <Field c={c} label="Generated (UTC)" value={meta.generatedAtUtc} />
      {full ? (
        <>
          <Field c={c} label="Model version" value={full.modelVersion} />
          <Field c={c} label="Selection gate" value={`q ${full.gate.q}, cap ${full.gate.cap}, arm ${full.gate.arm}`} />
          <Field c={c} label="Source" value={full.source} />
        </>
      ) : null}
    </View>
  );
}

export function SummaryBody({ view, c }: P & { view: SummaryView }) {
  return (
    <View style={{ gap: 12 }}>
      <StaleBanner c={c} stale={view.stale} decisionDate={view.decisionDate} />
      <MetaBlock c={c} meta={view} />
      <Text style={[s.h2, { color: c.fg }]} accessibilityRole="header">Published signals per horizon</Text>
      {view.noneText ? <Text style={[s.body, { color: c.fg }]}>{view.noneText}</Text> : null}
      {view.counts.map(([h, n]) => (
        <Field key={h} c={c} label={`Horizon ${h} sessions`} value={`${n} published`} />
      ))}
      <Disclaimer c={c} text={view.disclaimer} />
    </View>
  );
}

export function SignalCard({ signal, c }: P & { signal: SignalView }) {
  return (
    <View style={[s.card, { borderColor: c.border, backgroundColor: c.card }]} accessibilityLabel={`${signal.symbol}, horizon ${signal.horizon}`}>
      <Text style={[s.h2, { color: c.fg }]} accessibilityRole="header">{signal.symbol}</Text>
      <Field c={c} label="Horizon (sessions)" value={signal.horizon} />
      <Field c={c} label="Rank in horizon" value={signal.rank} />
      <Field c={c} label="Percentile" value={signal.percentile} />
      <Field c={c} label="Entry rule" value={signal.entryRule} />
      <Field c={c} label="Exit rule" value={signal.exitRule} />
      <Disclaimer c={c} text={signal.disclaimer} />
    </View>
  );
}

export function WatchRow({ row, c }: P & { row: WatchRowView }) {
  return (
    <View style={[s.card, { borderColor: c.border, backgroundColor: c.card }]} accessibilityLabel={`${row.symbol}, horizon ${row.horizon}`}>
      <Text style={[s.h2, { color: c.fg }]} accessibilityRole="header">{row.symbol}</Text>
      <Field c={c} label="Horizon (sessions)" value={row.horizon} />
      <Field c={c} label="Rank in horizon" value={row.rank} />
      <Field c={c} label="Percentile" value={row.percentile} />
      <Field c={c} label="Published" value={row.published ? "yes" : "no"} />
      {row.entryRule !== null ? <Field c={c} label="Entry rule" value={row.entryRule} /> : null}
      {row.exitRule !== null ? <Field c={c} label="Exit rule" value={row.exitRule} /> : null}
      <Disclaimer c={c} text={row.disclaimer} />
    </View>
  );
}
