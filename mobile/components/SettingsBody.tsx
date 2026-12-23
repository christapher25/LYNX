// Settings: the account tier as /v1/me says it, the app version from app.json, and the disclaimer as the API last sent it. Sign out is
// the button every screen has. The wording of the disclaimer is provisional and is never copied into the app.
import { Text, View } from "react-native";

import app from "../app.json";
import { Disclaimer, Field } from "./Parts.tsx";
import { type Palette, s } from "./styles.ts";

export default function SettingsBody({ tier, note, disclaimer, c }: { tier: string | null; note: string | null; disclaimer: string | null; c: Palette }) {
  return (
    <View style={s.stack}>
      {tier !== null ? <Field c={c} label="Account tier" value={tier} /> : <Text style={[s.body, { color: c.fg }]}>{note}</Text>}
      <Field c={c} label="App version" value={app.expo.version} />
      {disclaimer !== null ? <Disclaimer c={c} text={disclaimer} />
        : <Text style={[s.body, { color: c.fg }]}>No disclaimer has been received from the LYNX API in this session.</Text>}
    </View>
  );
}
