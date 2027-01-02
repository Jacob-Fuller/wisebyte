/* Wording that differs between the iPhone and Android apps */
import { Platform } from "react-native";
export const ANDROID = Platform.OS === "android";
export const STORE = ANDROID
  ? { name: "Google Play", account: "Google account", settings: "Google Play subscriptions", phone: "phone" }
  : { name: "App Store", account: "Apple ID", settings: "App Store account settings", phone: "iPhone" };
/* full-screen layers draw behind Android's status and navigation bars, like the rest of the app */
export const EDGE = ANDROID ? { statusBarTranslucent: true, navigationBarTranslucent: true } : {};
