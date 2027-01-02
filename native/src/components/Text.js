/* Android cuts off anything taller than a line's height (the tails of g and y in the headings), where iPhone lets it spill over.
   So on Android no line is shorter than its letters. On iPhone this is the ordinary Text. */
import React from "react";
import { Text as RNText, StyleSheet, Platform } from "react-native";

const TALL = 1.24;
function AndroidText({ style, ...p }) {
  const s = StyleSheet.flatten(style) || {};
  const need = s.fontSize && s.lineHeight ? Math.ceil(s.fontSize * TALL) : 0;
  return <RNText {...p} style={need > s.lineHeight ? [style, { lineHeight: need }] : style} />;
}
export const Text = Platform.OS === "android" ? AndroidText : RNText;
