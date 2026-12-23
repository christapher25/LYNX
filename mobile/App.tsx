// LYNX mobile app: sign in with an access token, then Summary, Signals and Watchlist as the LYNX API returns them.
// No decision logic, no trading, no navigation package: a simple switch between the sign-in and the signed-in screens.
// Whenever the app is not active its content is covered (lib/background.ts); after 5 minutes away the data in memory is dropped and
// loaded again on return. What the platform does not guarantee is listed in mobile/DEVICE_CHECK.md.
import { useCallback, useEffect, useRef, useState } from "react";
import { AppState, StatusBar, Text, View, useColorScheme } from "react-native";

import DataScreen from "./components/DataScreen.tsx";
import { StateBlock } from "./components/Parts.tsx";
import SignInScreen from "./components/SignInScreen.tsx";
import { DARK, LIGHT, s } from "./components/styles.ts";
import { BackgroundGuard } from "./lib/background.ts";
import type { PageLoader } from "./lib/refresh.ts";
import { deviceStore } from "./lib/secureStore.ts";
import { type Session, loadSession, signOut } from "./lib/session.ts";

const DEV: boolean = __DEV__;

type AppView = { kind: "loading" } | { kind: "signed_out"; notice: string | null } | { kind: "signed_in"; session: Session };

export default function App() {
  const c = useColorScheme() === "dark" ? DARK : LIGHT;
  const [state, setState] = useState<AppView>({ kind: "loading" });
  const [covered, setCovered] = useState(AppState.currentState !== "active");
  const loaderRef = useRef<PageLoader | null>(null);
  const register = useCallback((l: PageLoader | null) => {
    loaderRef.current = l;
  }, []);

  useEffect(() => {
    let live = true;
    void loadSession(deviceStore, DEV).then((session) => {
      if (live) setState(session ? { kind: "signed_in", session } : { kind: "signed_out", notice: null });
    });
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    const guard = new BackgroundGuard(
      () => Date.now(),
      { set: (fn, ms) => setTimeout(fn, ms), clear: (h) => clearTimeout(h as ReturnType<typeof setTimeout>) },
      { cover: setCovered, drop: () => loaderRef.current?.drop(), reload: () => void loaderRef.current?.reload() },
    );
    const sub = AppState.addEventListener("change", (next) => guard.onAppState(next));
    // A change between the first render and this line sent no event: apply the state as it is now (APP-3b round 1).
    if (typeof AppState.currentState === "string" && AppState.currentState !== "unknown") guard.onAppState(AppState.currentState);
    return () => {
      sub.remove();
      guard.dispose();
    };
  }, []);

  async function doSignOut(signInAgain: boolean) {
    loaderRef.current?.dispose();                              // answers still on the way are discarded
    const deleted = await signOut(deviceStore);
    const notice = !deleted
      ? "The access token could not be deleted from this device's secure storage. Sign in again or remove the app's data."
      : signInAgain ? "Your access token was not accepted. Sign in again with a valid token." : null;
    setState({ kind: "signed_out", notice });
  }

  return (
    <View style={[s.screen, { backgroundColor: c.bg, paddingTop: StatusBar.currentHeight ?? 44 }]}>
      <StatusBar barStyle={c === DARK ? "light-content" : "dark-content"} />
      {state.kind === "loading" ? <StateBlock c={c} kind="loading" text="LYNX is loading" /> : null}
      {state.kind === "signed_out" ? (
        <SignInScreen c={c} dev={DEV} notice={state.notice} onSignedIn={(session) => setState({ kind: "signed_in", session })} />
      ) : null}
      {state.kind === "signed_in" ? (
        <DataScreen c={c} session={state.session} onSignOut={(again) => void doSignOut(again)} register={register} />
      ) : null}
      {covered ? (
        <View style={[s.cover, { backgroundColor: c.bg }]} accessible accessibilityLabel="LYNX is hidden while the app is in the background">
          <Text style={[s.h1, { color: c.fg }]}>LYNX</Text>
        </View>
      ) : null}
    </View>
  );
}
