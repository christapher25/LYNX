// LYNX mobile app, first slice: sign in with an access token, then Summary, Signals and Watchlist as the LYNX API returns them.
// No decision logic, no trading, no navigation package: a simple switch between the sign-in and the signed-in screens.
import { useEffect, useState } from "react";
import { ActivityIndicator, StatusBar, View, useColorScheme } from "react-native";

import DataScreen from "./components/DataScreen.tsx";
import SignInScreen from "./components/SignInScreen.tsx";
import { DARK, LIGHT, s } from "./components/styles.ts";
import { deviceStore } from "./lib/secureStore.ts";
import { type Session, loadSession, signOut } from "./lib/session.ts";

const DEV: boolean = __DEV__;

type AppState = { kind: "loading" } | { kind: "signed_out"; notice: string | null } | { kind: "signed_in"; session: Session };

export default function App() {
  const c = useColorScheme() === "dark" ? DARK : LIGHT;
  const [state, setState] = useState<AppState>({ kind: "loading" });

  useEffect(() => {
    let live = true;
    void loadSession(deviceStore, DEV).then((session) => {
      if (live) setState(session ? { kind: "signed_in", session } : { kind: "signed_out", notice: null });
    });
    return () => {
      live = false;
    };
  }, []);

  async function doSignOut(signInAgain: boolean) {
    const deleted = await signOut(deviceStore);
    const notice = !deleted
      ? "The access token could not be deleted from this device's secure storage. Sign in again or remove the app's data."
      : signInAgain ? "Your access token was not accepted. Sign in again with a valid token." : null;
    setState({ kind: "signed_out", notice });
  }

  return (
    <View style={[s.screen, { backgroundColor: c.bg, paddingTop: StatusBar.currentHeight ?? 44 }]}>
      <StatusBar barStyle={c === DARK ? "light-content" : "dark-content"} />
      {state.kind === "loading" ? <ActivityIndicator accessibilityLabel="Loading" color={c.accent} /> : null}
      {state.kind === "signed_out" ? (
        <SignInScreen c={c} dev={DEV} notice={state.notice} onSignedIn={(session) => setState({ kind: "signed_in", session })} />
      ) : null}
      {state.kind === "signed_in" ? <DataScreen c={c} session={state.session} onSignOut={(again) => void doSignOut(again)} /> : null}
    </View>
  );
}
