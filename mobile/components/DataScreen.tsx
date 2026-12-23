// The signed-in screens: Summary, Signals and Watchlist, one API call each. All three tabs are always offered: the plan is never guessed,
// and a screen outside the plan shows the API's 403 as "Not in your plan". Requests go through lib/refresh.ts (one at a time, late
// answers discarded); a refresh is asked for by pulling down or with the Refresh button. Nothing is fetched on a timer.
import { useCallback, useEffect, useRef, useState } from "react";
import { AccessibilityInfo, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";

import { type Selection, detailOf } from "../lib/detail.ts";
import { PageLoader, type ScreenState, apiFetcher } from "../lib/refresh.ts";
import type { Session } from "../lib/session.ts";
import { type PageModel, type PageName, staleNotice } from "../lib/views.ts";
import { Button, MessageBlock, MetaBlock, SignalCard, StaleBanner, StateBlock, SummaryBody, WatchRow } from "./Parts.tsx";
import DetailScreen from "./DetailScreen.tsx";
import SettingsBody from "./SettingsBody.tsx";
import { type Palette, type ViewNode, s } from "./styles.ts";

const TABS: ReadonlyArray<[PageName, string]> = [["summary", "Summary"], ["signals", "Signals"], ["watchlist", "Watchlist"], ["settings", "Settings"]];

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

  const [open, setOpen] = useState<Selection | null>(null);
  const cards = useRef(new Map<number, ViewNode>());                        // to give the focus back to the row
  const returnTo = useRef<number | null>(null);
  const detail = detailOf(open, state.model);

  useEffect(() => {
    if (open && open.model !== state.model) setOpen(null);              // its data is gone: keep no reference to it
  }, [open, state.model]);

  useEffect(() => {
    if (open !== null || returnTo.current === null) return;
    const row = cards.current.get(returnTo.current);
    returnTo.current = null;
    if (row) AccessibilityInfo.sendAccessibilityEvent(row, "focus");
  }, [open]);

  const openRow = (index: number) => {
    if (state.model) setOpen({ model: state.model, index });
  };
  const cardRef = (index: number) => (node: ViewNode | null) => {
    if (node) cards.current.set(index, node);
    else cards.current.delete(index);
  };
  const close = useCallback(() => {
    setOpen((was) => {
      returnTo.current = was?.index ?? null;
      return null;
    });
  }, []);

  const refresh = () => void loaderRef.current?.refresh();
  const label = TABS.find(([n]) => n === state.page)?.[1] ?? "";

  return (
    <View style={[s.screen, { backgroundColor: c.bg }]}>
      <View style={[s.tabBar, { borderColor: c.control }]} accessibilityRole="tablist">
        {TABS.map(([name, tabLabel]) => (
          <Pressable
            key={name}
            accessibilityRole="tab"
            accessibilityLabel={tabLabel}
            accessibilityState={{ selected: state.page === name }}
            onPress={() => loaderRef.current?.show(name)}
            style={[s.tab, { backgroundColor: state.page === name ? c.accent : c.card, borderColor: c.control }]}
          >
            <Text style={[s.buttonText, { color: state.page === name ? c.onAccent : c.fg }]}>{tabLabel}</Text>
          </Pressable>
        ))}
      </View>
      <ScrollView
        style={detail ? s.hidden : s.screen /* kept mounted: the list keeps its place */}
        contentContainerStyle={s.content}
        refreshControl={<RefreshControl refreshing={state.busy} onRefresh={refresh} accessibilityLabel={`Refresh ${label}`} />}
      >
        <StaleBanner c={c} notice={staleNotice(state.model)} />
        <Text style={[s.h1, { color: c.fg }]} accessibilityRole="header">{label}</Text>
        <View accessibilityState={{ busy: state.busy }} accessibilityLabel={state.busy ? `${label} is loading` : undefined}>
          {state.model === null ? (
            state.busy ? <StateBlock c={c} kind="loading" text={`${label} is loading`} />
              : <StateBlock c={c} kind="empty" text="Nothing is shown. Use Refresh to ask the LYNX API again." />
          ) : (
            state.model.kind === "settings"
              ? <SettingsBody c={c} tier={state.model.tier} note={state.model.note} disclaimer={loaderRef.current?.disclaimer ?? null} />
              : <Body model={state.model} c={c} onSignInAgain={() => onSignOut(true)} onOpen={openRow} cardRef={cardRef} />
          )}
        </View>
        <View style={s.row}>
          <Button c={c} label="Refresh" hint={`Asks the LYNX API again for ${label}`} onPress={refresh} disabled={state.busy} />
          <Button c={c} label="Sign out" hint="Deletes the access token from this device" onPress={() => onSignOut(false)} />
        </View>
      </ScrollView>
      {detail ? <DetailScreen detail={detail} c={c} onClose={close} /> : null}
    </View>
  );
}

type BodyProps = {
  model: Exclude<PageModel, { kind: "settings" }>; c: Palette; onSignInAgain: () => void;
  onOpen: (index: number) => void; cardRef: (index: number) => (node: ViewNode | null) => void;
};

function Body({ model, c, onSignInAgain, onOpen, cardRef }: BodyProps) {
  switch (model.kind) {
    case "message":
      return <MessageBlock model={model} c={c} onSignInAgain={onSignInAgain} />;
    case "summary":
      return <SummaryBody view={model.view} c={c} />;
    case "signals":
      return (
        <View style={s.stack}>
          <MetaBlock c={c} meta={model.view} />
          {model.view.emptyText ? <StateBlock c={c} kind="empty" text={model.view.emptyText} /> : null}
          {model.view.signals.map((sig, i) => <SignalCard key={`${i}`} signal={sig} c={c} onOpen={() => onOpen(i)} cardRef={cardRef(i)} />)}
        </View>
      );
    case "watchlist":
      return (
        <View style={s.stack}>
          <MetaBlock c={c} meta={model.view} />
          {model.view.emptyText ? <StateBlock c={c} kind="empty" text={model.view.emptyText} /> : null}
          {model.view.rows.map((row, i) => <WatchRow key={`${i}`} row={row} c={c} onOpen={() => onOpen(i)} cardRef={cardRef(i)} />)}
        </View>
      );
  }
}
