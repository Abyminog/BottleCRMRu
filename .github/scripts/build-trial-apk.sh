#!/usr/bin/env bash
set -euo pipefail
umask 077
case "$BRANCH" in
  l10n-ru) app_id=io.bottlecrm.ru.trial ;;
  extensions) app_id=io.bottlecrm.extensions.trial ;;
  *) exit 1 ;;
esac
cd "$RUNNER_TEMP/source/mobile"
[[ ! -e android/key.properties && ! -e android/app/google-services.json ]]
[[ -f lib/screens/auth/server_gate.dart && -f lib/services/server_connection.dart ]]
install -Dm644 ../LICENSE android/app/src/main/assets/BottleCRM-LICENSE
flutter pub get --enforce-lockfile
flutter analyze --no-pub --no-fatal-infos
flutter test --no-pub test/unit/api_config_test.dart test/unit/server_connection_test.dart test/screens/auth/server_gate_test.dart

# Create one disposable signing identity for this attempt. Only the public
# certificate fingerprint leaves this runner.
keydir="$(mktemp -d "$RUNNER_TEMP/signing.XXXXXXXX")"
trap 'rm -f -- "$keydir/trial.p12" android/key.properties' EXIT
export TRIAL_PASS
TRIAL_PASS="$(openssl rand -hex 32)"
echo "::add-mask::$TRIAL_PASS"
keytool -genkeypair -alias trial -storetype PKCS12 -keystore "$keydir/trial.p12" \
  -storepass:env TRIAL_PASS -keypass:env TRIAL_PASS -keyalg RSA -keysize 3072 \
  -validity 365 -dname 'CN=BottleCRMRu Trial' -noprompt
expected="$(keytool -exportcert -alias trial -keystore "$keydir/trial.p12" \
  -storepass:env TRIAL_PASS | sha256sum | cut -d' ' -f1)"
printf 'storeFile=%s\nkeyAlias=trial\nstorePassword=%s\nkeyPassword=%s\n' \
  "$keydir/trial.p12" "$TRIAL_PASS" "$TRIAL_PASS" > android/key.properties
unset TRIAL_PASS
export ORG_GRADLE_PROJECT_trialChannel="$BRANCH"
flutter build apk --release --no-pub
apk=build/app/outputs/flutter-apk/app-release.apk
tools="$(find "$ANDROID_HOME/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)"
fail() {
  echo "::error::$1" >&2
  exit 1
}
[[ -s "$apk" ]] || fail "Release APK not found."
[[ -x "$tools/apksigner" && -x "$tools/aapt" ]] || fail "Missing Android verification tools."

# Build Tools 37 changed the signer label. Hash the verified certificate
# itself, using the same DER encoding as keytool -exportcert.
"$tools/apksigner" verify --print-certs-pem "$apk" > "$keydir/cert.txt" ||
  fail "APK signature verification failed."
[[ "$(grep -c '^-----BEGIN CERTIFICATE-----$' "$keydir/cert.txt")" == 1 ]] ||
  fail "Expected exactly one trial signing certificate."
actual="$(openssl x509 -in "$keydir/cert.txt" -outform DER | sha256sum | cut -d' ' -f1)" ||
  fail "Cannot read the verified trial signing certificate."
[[ "$actual" =~ ^[a-f0-9]{64}$ && "$actual" == "$expected" ]] ||
  fail "APK signing certificate does not match this build's key."

"$tools/aapt" dump badging "$apk" > "$keydir/badging.txt" || fail "Cannot read APK metadata."
grep -Fq "package: name='$app_id'" "$keydir/badging.txt" || fail "Unexpected trial application ID."
grep -Fq "uses-permission: name='android.permission.INTERNET'" "$keydir/badging.txt" ||
  fail "Missing INTERNET permission."
if grep -q '^application-debuggable' "$keydir/badging.txt"; then
  fail "The trial APK must not be debuggable."
fi
python3 "$GITHUB_WORKSPACE/.github/scripts/check-trial-apk.py" "$apk" || fail "APK content check failed."
cp "$apk" "$GITHUB_WORKSPACE/trial.apk"
checksum="$(sha256sum "$apk" | cut -d' ' -f1)"
printf 'app_id=%s\ncertificate=%s\nchecksum=%s\n' "$app_id" "$actual" "$checksum" >> "$GITHUB_OUTPUT"
printf 'Application ID: %s\n\nSigning certificate SHA-256: %s\n\nAPK SHA-256: %s\n' \
  "$app_id" "$actual" "$checksum" >> "$GITHUB_STEP_SUMMARY"
