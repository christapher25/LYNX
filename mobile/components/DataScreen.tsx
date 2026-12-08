// The signed-in screens: Summary, Signals and Watchlist, one API call each. All three tabs are always offered: the plan is never guessed,
// and a screen outside the plan shows the API's 403 as "Not in your plan". Requests go through lib/refresh.ts (one at a time, late
// answers discarded); a refresh is asked for by pulling down or with the Refresh button. Nothing is fetched on a timer.
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { PageLoader, type ScreenState, apiFetcher } from "../lib/refresh.ts";
import type { Session } from "../lib/session.ts";
import type { PageModel, PageName } from "../lib/views.ts";
import { Button, MessageBlock, MetaBlock, SignalCard, StaleBanner, SummaryBody, WatchRow } from "./Parts.tsx";
import { type Palette, s } from "./styles.ts";

const TABS: ReadonlyArray<[PageName, string]> = [["summary", "Summary"], ["signals", "Signals"], ["watchlist", "Watchlist"]];

type Props = { c: Palette; session: Session; onSignOut: (signInAgain: boolean) => void; register: (loader: PageLoader | null) => void };

export default function DataScreen({ c, session, onSignOut, register }: Props) {
  const [state, setState] = useState<ScreenState>({ page: "summary", model: null, busy: true });
  const loaderRef = useRef<PageLoader | null>(null);

  useEffect(() => {
    const loader = new PageLoader(apiFetcher(session), setState);
    loaderRef.current = loader;
    register(loader);
    loader.show("summary");
    return () => {
      loader.dispose();                                     // sign-out or unmount: later answers are discarded
      register(null);
      loaderRef.current = null;
    };
  }, [session, register]);

  const refresh = () => void loaderRef.current?.refresh();
  const label = TABS.find(([n]) => n === state.page)?.[1] ?? "";

  return (
    <View style={[s.screen, { backgroundColor: c.bg }]}>
      <View style={[s.row, { padding: 12, borderBottomWidth: 1, borderColor: c.border }]} accessibilityRole="tablist">
        {TABS.map(([name, tabLabel]) => (
          <Pressable
            key={name}
            accessibilityRole="tab"
            accessibilityLabel={tabLabel}
            accessibilityState={{ selected: state.page === name }}
            onPress={() => loaderRef.current?.show(name)}
            style={[s.tab, { backgroundColor: state.page === name ? c.accent : c.card }]}
          >
            <Text style={[s.buttonText, { color: state.page === name ? c.onAccent : c.fg }]}>{tabLabel}</Text>
          </Pressable>
        ))}
      </View>
      <ScrollView
        contentContainerStyle={s.content}
        refreshControl={<RefreshControl refreshing={state.busy} onRefresh={refresh} accessibilityLabel={`Refresh ${label}`} />}
      >
        <Text style={[s.h1, { color: c.fg }]} accessibilityRole="header">{label}</Text>
        <View accessibilityState={{ busy: state.busy }} accessibilityLabel={state.busy ? `${label} is loading` : undefined}>
          {state.model === null ? (
            state.busy ? <ActivityIndicator accessibilityLabel="Loading" color={c.accent} /> : (
              <Text style={[s.body, { color: c.fg }]}>Nothing is shown. Use Refresh to ask the LYNX API again.</Text>
            )
          ) : (
            <Body model={state.model} c={c} onSignInAgain={() => onSignOut(true)} />
          )}
        </View>
        <View style={s.row}>
          <Button c={c} label="Refresh" hint={`Asks the LYNX API again for ${label}`} onPress={refresh} disabled={state.busy} />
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
