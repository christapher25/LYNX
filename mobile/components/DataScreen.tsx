// The signed-in screens: Summary, Signals and Watchlist, one API call each. All three tabs are always offered: the plan is never guessed,
// and a screen outside the plan shows the API's 403 as "Not in your plan".
import { useCallback, useEffect, useRef, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, Text, View } from "react-native";

import { ENDPOINTS, callApi } from "../lib/client.ts";
import type { Session } from "../lib/session.ts";
import { type PageModel, type PageName, pageModel } from "../lib/views.ts";
import { Button, MessageBlock, MetaBlock, SignalCard, StaleBanner, SummaryBody, WatchRow } from "./Parts.tsx";
import { type Palette, s } from "./styles.ts";

const TABS: ReadonlyArray<[PageName, string]> = [["summary", "Summary"], ["signals", "Signals"], ["watchlist", "Watchlist"]];

export default function DataScreen({ c, session, onSignOut }: { c: Palette; session: Session; onSignOut: (signInAgain: boolean) => void }) {
  const [page, setPage] = useState<PageName>("summary");
  const [model, setModel] = useState<PageModel | null>(null);
  const seq = useRef(0);

  const load = useCallback(async (p: PageName) => {
    const mine = ++seq.current;
    setModel(null);
    const state = await callApi(ENDPOINTS[p], session.token, session.address);
    if (mine === seq.current) setModel(pageModel(p, state));
  }, [session]);

  useEffect(() => {
    void load(page);
  }, [page, load]);

  return (
    <View style={[s.screen, { backgroundColor: c.bg }]}>
      <View style={[s.row, { padding: 12, borderBottomWidth: 1, borderColor: c.border }]} accessibilityRole="tablist">
        {TABS.map(([name, label]) => (
          <Pressable
            key={name}
            accessibilityRole="tab"
            accessibilityLabel={label}
            accessibilityState={{ selected: page === name }}
            onPress={() => setPage(name)}
            style={[s.button, { backgroundColor: page === name ? c.accent : c.card }]}
          >
            <Text style={[s.buttonText, { color: page === name ? c.onAccent : c.fg }]}>{label}</Text>
          </Pressable>
        ))}
      </View>
      <ScrollView contentContainerStyle={s.content}>
        {model === null ? <ActivityIndicator accessibilityLabel="Loading" color={c.accent} /> : <Body model={model} c={c} onSignInAgain={() => onSignOut(true)} />}
        <View style={s.row}>
          <Button c={c} label="Refresh" hint="Asks the LYNX API again" onPress={() => void load(page)} />
          <Button c={c} label="Sign out" hint="Deletes the access token from this device" onPress={() => onSignOut(false)} />
        </View>
      </ScrollView>
    </View>
  );
}

function Body({ model, c, onSignInAgain }: { model: PageModel; c: Palette; onSignInAgain: () => void }) {
  switch (model.kind) {
    case "message":
      return <MessageBlock model={model} c={c} onSignInAgain={onSignInAgain} />;
    case "summary":
      return <SummaryBody view={model.view} c={c} />;
    case "signals":
      return (
        <View style={{ gap: 12 }}>
          <StaleBanner c={c} stale={model.view.stale} decisionDate={model.view.decisionDate} />
          <MetaBlock c={c} meta={model.view} />
          {model.view.emptyText ? <Text style={[s.body, { color: c.fg }]}>{model.view.emptyText}</Text> : null}
          {model.view.signals.map((sig, i) => <SignalCard key={`${i}`} signal={sig} c={c} />)}
        </View>
      );
    case "watchlist":
      return (
        <View style={{ gap: 12 }}>
          <StaleBanner c={c} stale={model.view.stale} decisionDate={model.view.decisionDate} />
          <MetaBlock c={c} meta={model.view} />
          {model.view.emptyText ? <Text style={[s.body, { color: c.fg }]}>{model.view.emptyText}</Text> : null}
          {model.view.rows.map((row, i) => <WatchRow key={`${i}`} row={row} c={c} />)}
        </View>
      );
  }
}
