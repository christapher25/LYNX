// Sign-in: the API address and the access token. The token field is cleared after every attempt; the token is kept only by
// lib/session.ts in the secure store.
import { useState } from "react";
import { ScrollView, Text, TextInput, View } from "react-native";

import { type Session, signIn } from "../lib/session.ts";
import { deviceStore } from "../lib/secureStore.ts";
import { Button, useAnnounce } from "./Parts.tsx";
import { type Palette, s } from "./styles.ts";

export default function SignInScreen({ c, dev, notice, onSignedIn }: { c: Palette; dev: boolean; notice: string | null; onSignedIn: (x: Session) => void }) {
  const [address, setAddress] = useState("");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    setBusy(true);
    setError(null);
    const r = await signIn(address, token, { store: deviceStore, dev });
    setToken("");
    setBusy(false);
    if (r.ok) onSignedIn(r.session);
    else setError(r.text);
  }

  useAnnounce(error);
  const inputStyle = [s.input, { borderColor: c.border, color: c.fg, backgroundColor: c.card }];
  return (
    <ScrollView style={[s.screen, { backgroundColor: c.bg }]} contentContainerStyle={s.content} keyboardShouldPersistTaps="handled">
      <Text style={[s.h1, { color: c.fg }]} accessibilityRole="header">LYNX research signals</Text>
      <Text style={[s.body, { color: c.fg }]}>
        LYNX is an academic research project. It publishes weekly stock signals for the Indian market from a pre-registered model and a
        selection gate, and records them so their results can be checked later.
      </Text>
      <Text style={[s.body, { color: c.fg, fontWeight: "700" }]}>
        LYNX is informational only and is not investment advice. LYNX never places trades and does not connect to any brokerage.
      </Text>
      <Text style={[s.body, { color: c.fg }]}>
        This app only shows what the LYNX API returns: a summary, the published signals and a watchlist, depending on your plan.
      </Text>
      {notice ? <Text style={[s.body, { color: c.fg }]} accessibilityRole="alert" accessibilityLiveRegion="polite">{notice}</Text> : null}
      {error ? <Text style={[s.body, { color: c.fg }]} accessibilityRole="alert" accessibilityLiveRegion="assertive">{error}</Text> : null}
      <View style={{ gap: 6 }}>
        <Text style={[s.body, { color: c.fg }]} nativeID="addressLabel">LYNX API address</Text>
        <TextInput
          style={inputStyle}
          value={address}
          onChangeText={setAddress}
          accessibilityLabel="LYNX API address"
          accessibilityLabelledBy="addressLabel"
          placeholder="https://"
          placeholderTextColor={c.muted}
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="url"
          inputMode="url"
          textContentType="URL"
        />
      </View>
      <View style={{ gap: 6 }}>
        <Text style={[s.body, { color: c.fg }]} nativeID="tokenLabel">Access token</Text>
        <TextInput
          style={inputStyle}
          value={token}
          onChangeText={setToken}
          accessibilityLabel="Access token"
          accessibilityLabelledBy="tokenLabel"
          secureTextEntry
          autoCapitalize="none"
          autoCorrect={false}
          autoComplete="off"
          importantForAutofill="no"
          textContentType="none"
        />
      </View>
      <Button c={c} label={busy ? "Checking..." : "Sign in"} hint="Checks the access token with the LYNX API" onPress={submit} disabled={busy} />
    </ScrollView>
  );
}
