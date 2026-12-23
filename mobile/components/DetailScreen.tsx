// One row, in full. Nothing is requested, drawn or calculated here: lib/detail.ts holds what is shown. It closes with the labelled
// button or the Android back button; the data screen closes it when its data goes.
import { useEffect, useRef } from "react";
import { AccessibilityInfo, BackHandler, ScrollView, Text, View } from "react-native";

import type { Detail } from "../lib/detail.ts";
import { Button, Disclaimer, Field, StaleBanner } from "./Parts.tsx";
import { type Palette, type TextNode, s } from "./styles.ts";

export default function DetailScreen({ detail, c, onClose }: { detail: Detail; c: Palette; onClose: () => void }) {
  const heading = useRef<TextNode>(null);

  useEffect(() => {
    if (heading.current) AccessibilityInfo.sendAccessibilityEvent(heading.current, "focus");
    const back = BackHandler.addEventListener("hardwareBackPress", () => {
      onClose();
      return true;                                                      // handled: the app does not close
    });
    return () => back.remove();
  }, [onClose]);

  return (
    <ScrollView style={s.screen} contentContainerStyle={s.content}>
      <StaleBanner c={c} notice={detail.stale} />
      <Text ref={heading} style={[s.h1, { color: c.fg }]} accessibilityRole="header">{detail.symbol}</Text>
      <View style={[s.card, { borderColor: c.control, backgroundColor: c.card }]}>
        <Text style={[s.body, { color: c.fg }]}>{detail.publishedText}</Text>
        {detail.note ? <Text style={[s.small, { color: c.muted }]}>{detail.note}</Text> : null}
        {detail.fields.map(([label, value]) => <Field key={label} c={c} label={label} value={value} />)}
        <Disclaimer c={c} text={detail.disclaimer} />
      </View>
      <View style={s.row}>
        <Button c={c} label="Close details" hint="Returns to the list" onPress={onClose} />
      </View>
    </ScrollView>
  );
}
