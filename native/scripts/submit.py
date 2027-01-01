"""Submits a finished Wisebyte version to App Review through the App Store Connect API. Never prints the key. Release stays manual."""
import json, os, re, sys, time, urllib.request, urllib.error
import jwt
VERSION, BUILD, APP = "1.0.1", "22", "6818404230"
k = os.environ.get("APP_STORE_CONNECT_PRIVATE_KEY", "")
if k.startswith("@file:"): k = open(k[6:]).read()
elif k.startswith("@env:"): k = os.environ.get(k[5:], "")
k = k.replace("\\n", "\n").strip().strip('"'); m = re.search(r"-----BEGIN PRIVATE KEY-----(.*?)-----END PRIVATE KEY-----", k, re.S)
body = re.sub(r"\s+", "", m.group(1) if m else k)
pem = "-----BEGIN PRIVATE KEY-----\n" + "\n".join(body[i:i+64] for i in range(0, len(body), 64)) + "\n-----END PRIVATE KEY-----\n"
def api(method, path, data=None, soft=False):
    tok = jwt.encode({"iss": os.environ["APP_STORE_CONNECT_ISSUER_ID"], "iat": int(time.time()), "exp": int(time.time()) + 900, "aud": "appstoreconnect-v1"}, pem, algorithm="ES256", headers={"kid": os.environ["APP_STORE_CONNECT_KEY_IDENTIFIER"]})
    r = urllib.request.Request("https://api.appstoreconnect.apple.com/v1" + path, method=method, data=json.dumps({"data": data}).encode() if data is not None else None, headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r) as x: t = x.read(); return json.loads(t) if t else {}
    except urllib.error.HTTPError as e:
        msg = [(z.get("code"), z.get("detail"), (z.get("meta") or {}).get("associatedErrors")) for z in json.loads(e.read() or b"{}").get("errors", [])]
        print("REFUSED", method, path, e.code, json.dumps(msg)[:3000])
        if soft: return None
        sys.exit(1)
v = api("GET", f"/apps/{APP}/appStoreVersions?filter[versionString]={VERSION}&filter[platform]=IOS")["data"][0]; V = v["id"]; a = v["attributes"]
print("version", a["versionString"], a["appStoreState"], a["releaseType"])
if a["appStoreState"] not in ("PREPARE_FOR_SUBMISSION", "DEVELOPER_REJECTED"): sys.exit("Nothing to submit")
if a["releaseType"] != "MANUAL": api("PATCH", f"/appStoreVersions/{V}", {"type": "appStoreVersions", "id": V, "attributes": {"releaseType": "MANUAL"}})
for _ in range(40):
    b = [x for x in api("GET", f"/builds?filter[app]={APP}&filter[version]={BUILD}&filter[preReleaseVersion.version]={VERSION}")["data"]]
    if b and b[0]["attributes"]["processingState"] == "VALID": break
    time.sleep(30)
else: sys.exit("Build not ready")
api("PATCH", f"/appStoreVersions/{V}/relationships/build", {"type": "builds", "id": b[0]["id"]}); print("build attached", BUILD)
NEWS = """• Test yourself on the words you've saved and the quotes you've read, and master them
• A clear next step on your temple each day
• Scroll keeps your place, remembers what you've read and avoids repeats
• The Daily Trial only asks about lessons you've done and words you've saved
• Fairer word questions, more quotes and bolder, easier-to-read text
• Emergency advice now covers more countries
• Forgot your password? You can now ask for a new code
• Deleting your account clears everything on your device, and resetting your progress clears your backup too"""
OLD = "• Spaced review brings ideas and words back just before you'd forget them"
NEW = "• Spaced review brings lessons back just before you'd forget them\n• Test yourself on your words and quotes until you've mastered them"
for l in api("GET", f"/appStoreVersions/{V}/appStoreVersionLocalizations")["data"]:
    d = l["attributes"]["description"].replace(OLD, NEW); assert NEW in d, l["attributes"]["locale"]
    api("PATCH", "/appStoreVersionLocalizations/" + l["id"], {"type": "appStoreVersionLocalizations", "id": l["id"], "attributes": {"whatsNew": NEWS, "description": d}}); print("text", l["attributes"]["locale"])
r = api("GET", f"/appStoreVersions/{V}/appStoreReviewDetail")["data"]; n = r["attributes"]["notes"]; line = "the Daily Trial only asks about completed lessons and saved words."
if "Test my words" not in n:
    assert line in n
    n = n.replace(line, line + "\n- New: Library > Vocabulary > Test my words (after 4 saved words) and Library > Expression > Test my quotes (after 4 quotes). A Start/Next button under the temple opens the next daily activity.\n- Apple's standard rating prompt may appear after a user completes all five daily activities for the second time.", 1)
    api("PATCH", "/appStoreReviewDetails/" + r["id"], {"type": "appStoreReviewDetails", "id": r["id"], "attributes": {"notes": n}})
print("review notes done")
for i in api("GET", f"/apps/{APP}/appInfos")["data"]:
    if i["attributes"].get("appStoreState") == "READY_FOR_SALE" or i["attributes"].get("state") == "READY_FOR_DISTRIBUTION": continue
    g = api("GET", f"/appInfos/{i['id']}/ageRatingDeclaration")["data"]; print("unanswered age questions", [q for q, w in g["attributes"].items() if w is None])
    for q in ("datingAndRelationships", "sharedLocation"):
        if q in g["attributes"] and g["attributes"][q] is None:
            api("PATCH", "/ageRatingDeclarations/" + g["id"], {"type": "ageRatingDeclarations", "id": g["id"], "attributes": {q: False}}, soft=True)
open_ = api("GET", f"/reviewSubmissions?filter[app]={APP}&filter[platform]=IOS&filter[state]=READY_FOR_REVIEW")["data"]
s = open_[0] if open_ else api("POST", "/reviewSubmissions", {"type": "reviewSubmissions", "attributes": {"platform": "IOS"}, "relationships": {"app": {"data": {"type": "apps", "id": APP}}}})["data"]
if not api("GET", f"/reviewSubmissions/{s['id']}/items")["data"]:
    api("POST", "/reviewSubmissionItems", {"type": "reviewSubmissionItems", "relationships": {"reviewSubmission": {"data": {"type": "reviewSubmissions", "id": s["id"]}}, "appStoreVersion": {"data": {"type": "appStoreVersions", "id": V}}}})
api("PATCH", "/reviewSubmissions/" + s["id"], {"type": "reviewSubmissions", "id": s["id"], "attributes": {"submitted": True}})
time.sleep(10); a = api("GET", f"/appStoreVersions/{V}")["data"]["attributes"]; print("NOW", a["versionString"], a["appStoreState"], a["releaseType"])
sys.exit(0 if a["appStoreState"] in ("WAITING_FOR_REVIEW", "IN_REVIEW") else 1)
