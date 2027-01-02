/* Android only. expo-audio declares background-playback and recording services that Wisebyte doesn't use;
   leaving them in would mean declaring them to Google Play. Nothing here touches the iPhone app. */
const { withAndroidManifest } = require("expo/config-plugins");
const UNUSED = ["expo.modules.audio.service.AudioControlsService", "expo.modules.audio.service.AudioRecordingService"];
module.exports = config => withAndroidManifest(config, c => {
  const m = c.modResults.manifest, app = m.application[0];
  m.$["xmlns:tools"] = "http://schemas.android.com/tools";
  app.service = (app.service || []).filter(s => !UNUSED.includes(s.$["android:name"]));
  for (const n of UNUSED) app.service.push({ $: { "android:name": n, "tools:node": "remove" } });
  return c;
});
