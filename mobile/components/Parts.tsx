// Building blocks for the three data screens. Everything is shown exactly as the API sent it, in the API's sequence; every card, row
// and the summary carry their disclaimer in full.
import { type ReactNode, useEffect } from "react";
import { AccessibilityInfo, ActivityIndicator, Pressable, Text, View } from "react-native";

import { type FullMeta, type Meta, NOT_PUBLISHED_NOTE, type PageModel, type SignalView, type SummaryView, type WatchRowView, publishedText }
  from "../lib/views.ts";
import { cardSentence } from "../lib/detail.ts";
import { type Palette, type ViewNode, s } from "./styles.ts";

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
      style={[s.button, { backgroundColor: disabled ? c.disabledBg : c.accent, borderColor: disabled ? c.control : c.accent }]}
    >
      <Text style={[s.buttonText, { color: disabled ? c.disabledFg : c.onAccent }]}>{label}</Text>
    </Pressable>
  );
}

export function Field({ label, value, c }: P & { label: string; value: ReactNode }) {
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

type StateProps = P & { kind: "loading" | "empty" | "error"; title?: string; text: string; children?: ReactNode };

/** Every loading, empty and error state: the same card, said aloud when it appears or changes. */
export function StateBlock({ kind, title, text, children, c }: StateProps) {
  useAnnounce(title ? `${title}. ${text}` : text);
  return (
    <View style={[s.card, { borderColor: c.control, backgroundColor: c.card }]} accessibilityRole={kind === "error" ? "alert" : undefined}
      accessibilityLiveRegion={kind === "error" ? "assertive" : "polite"}>
      {kind === "loading" ? <ActivityIndicator accessibilityLabel="Loading" color={c.accent} /> : null}
      {title ? <Text style={[s.h2, { color: c.fg }]}>{title}</Text> : null}
      <Text style={[s.body, { color: c.fg }]}>{text}</Text>
      {children}
    </View>
  );
}

export function MessageBlock({ model, c, onSignInAgain }: P & { model: Extract<PageModel, { kind: "message" }>; onSignInAgain: () => void }) {
  return (
    <StateBlock c={c} kind="error" title={model.title} text={model.text}>
      {model.signInAgain ? <Button c={c} label="Sign in again" hint="Signs out and opens the sign-in screen" onPress={onSignInAgain} /> : null}
    </StateBlock>
  );
}

export function StaleBanner({ notice, c }: P & { notice: string | null }) {
  useAnnounce(notice);
  if (notice === null) return null;
  return (
    <View style={[s.banner, { backgroundColor: c.warn }]} accessibilityRole="alert" accessibilityLiveRegion="polite">
      <Text style={[s.body, { color: c.fg }]}>{notice}</Text>
    </View>
  );
}

export function MetaBlock({ meta, c }: P & { meta: Meta | FullMeta }) {
  const full = "modelVersion" in meta ? meta : null;
  return (
    <View style={s.tight}>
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
    <View style={s.stack}>
      <MetaBlock c={c} meta={view} />
      <Text style={[s.h2, { color: c.fg }]}>Published signals per horizon</Text>
      {view.noneText ? <StateBlock c={c} kind="empty" text={view.noneText} /> : null}
      {view.counts.map(([h, n]) => (
        <Field key={h} c={c} label={`Horizon ${h} sessions`} value={`${n} published`} />
      ))}
      <Disclaimer c={c} text={view.disclaimer} />
    </View>
  );
}

type Opens = { onOpen: () => void; cardRef: (node: ViewNode | null) => void };

export function SignalCard({ signal, c, onOpen, cardRef }: P & Opens & { signal: SignalView }) {
  return (
    <Pressable ref={cardRef} style={[s.card, { borderColor: c.control, backgroundColor: c.card }]} onPress={onOpen}
      accessibilityRole="button" accessibilityLabel={cardSentence(signal)} accessibilityHint="Opens the details">
      <Text style={[s.h2, { color: c.fg }]}>{signal.symbol}</Text>
      <Field c={c} label="Horizon (sessions)" value={signal.horizon} />
      <Field c={c} label="Rank in horizon" value={signal.rank} />
      <Field c={c} label="Percentile" value={signal.percentile} />
      <Field c={c} label="Entry rule" value={signal.entryRule} />
      <Field c={c} label="Exit rule" value={signal.exitRule} />
      <Disclaimer c={c} text={signal.disclaimer} />
    </Pressable>
  );
}

export function WatchRow({ row, c, onOpen, cardRef }: P & Opens & { row: WatchRowView }) {
  return (
    <Pressable ref={cardRef} style={[s.card, { borderColor: c.control, backgroundColor: c.card }]} onPress={onOpen}
      accessibilityRole="button" accessibilityLabel={cardSentence(row)} accessibilityHint="Opens the details">
      <Text style={[s.h2, { color: c.fg }]}>{row.symbol}</Text>
      <Field c={c} label="Horizon (sessions)" value={row.horizon} />
      <Field c={c} label="Rank in horizon" value={row.rank} />
      <Field c={c} label="Percentile" value={row.percentile} />
      <Text style={[s.body, { color: c.fg }]}>{publishedText(row.published)}</Text>
      {row.published ? null : <Text style={[s.small, { color: c.muted }]}>{NOT_PUBLISHED_NOTE}</Text>}
      {row.entryRule !== null ? <Field c={c} label="Entry rule" value={row.entryRule} /> : null}
      {row.exitRule !== null ? <Field c={c} label="Exit rule" value={row.exitRule} /> : null}
      <Disclaimer c={c} text={row.disclaimer} />
    </Pressable>
  );
}
