#!/usr/bin/env bash
set -eo pipefail

usage() {
  cat <<'HELP'
Usage: bash ios/build-release.sh simulator|archive|export

simulator   Build a Debug .app. Set SIMULATOR_UDID to install and launch it.
archive     Build a signed Release .xcarchive. Set DEVELOPMENT_TEAM and BUNDLE_ID.
export      Export a local IPA from an existing archive.

Optional: IOS_OUTPUT_DIR, ARCHIVE_PATH, BUILD_NUMBER, EXPORT_OPTIONS_PLIST,
          EXPORT_METHOD (default app-store-connect), ALLOW_PROVISIONING_UPDATES=1
HELP
}

fail() { echo "$*" >&2; exit 1; }
[[ $# == 1 ]] || { usage; exit 2; }
case "$1" in
  -h|--help) usage; exit 0 ;;
  simulator|archive|export) ;;
  *) usage; exit 2 ;;
esac

ios=$(cd "$(dirname "$0")" && pwd)
output=${IOS_OUTPUT_DIR:-"$ios/build"}
archive=${ARCHIVE_PATH:-"$output/ZFXX.xcarchive"}
command -v xcrun >/dev/null || fail '请在已安装 Xcode 的 Mac 上运行。'
xcrun --find xcodebuild >/dev/null || fail '请先在 Xcode 中选择 Command Line Tools。'
mkdir -p "$output"

project=(-project "$ios/ZFXX.xcodeproj" -scheme ZFXX -derivedDataPath "$output/DerivedData")
signing=()
if [[ ${ALLOW_PROVISIONING_UPDATES:-0} == 1 ]]; then
  signing+=(-allowProvisioningUpdates)
fi

case "$1" in
  simulator)
    bundle=${BUNDLE_ID:-org.zfxx.member}
    destination='generic/platform=iOS Simulator'
    if [[ -n ${SIMULATOR_UDID:-} ]]; then
      destination="platform=iOS Simulator,id=$SIMULATOR_UDID"
    fi
    xcrun xcodebuild "${project[@]}" -configuration Debug -destination "$destination" \
      CODE_SIGNING_ALLOWED=NO "ZFXX_ENVIRONMENT=${ZFXX_ENVIRONMENT:-development}" \
      "PRODUCT_BUNDLE_IDENTIFIER=$bundle" build
    app="$output/DerivedData/Build/Products/Debug-iphonesimulator/ZFXX.app"
    [[ -d "$app" ]] || fail '找不到模拟器 .app。'
    if [[ -n ${SIMULATOR_UDID:-} ]]; then
      xcrun simctl bootstatus "$SIMULATOR_UDID" -b
      xcrun simctl install "$SIMULATOR_UDID" "$app"
      xcrun simctl launch "$SIMULATOR_UDID" "$bundle"
    fi
    echo "$app"
    ;;
  archive)
    [[ -n ${DEVELOPMENT_TEAM:-} && -n ${BUNDLE_ID:-} ]] || fail '请设置 DEVELOPMENT_TEAM 和协会注册的 BUNDLE_ID。'
    # Validate the same inputs used by Xcode before waiting for signing or compilation.
    xcrun python3 "$ios/generate-info.py" "$ios/ZFXX/Info.plist" \
      "$ios/../server/client-endpoints.json" "$output/ReleaseOrigin.plist" Release
    if [[ -n ${BUILD_NUMBER:-} ]]; then
      [[ $BUILD_NUMBER =~ ^[1-9][0-9]*$ ]] || fail 'BUILD_NUMBER 须为正整数。'
      signing+=("CURRENT_PROJECT_VERSION=$BUILD_NUMBER")
    fi
    xcrun xcodebuild "${project[@]}" -configuration Release -destination 'generic/platform=iOS' \
      -archivePath "$archive" "DEVELOPMENT_TEAM=$DEVELOPMENT_TEAM" \
      "PRODUCT_BUNDLE_IDENTIFIER=$BUNDLE_ID" "${signing[@]}" archive
    [[ -f "$archive/Products/Applications/ZFXX.app/Info.plist" ]] || fail '归档缺少 ZFXX.app。'
    echo "$archive"
    ;;
  export)
    [[ -f "$archive/Products/Applications/ZFXX.app/Info.plist" ]] || fail '请先归档，或通过 ARCHIVE_PATH 指定已有 .xcarchive。'
    job=$(mktemp -d "$output/export.XXXXXX")
    options=${EXPORT_OPTIONS_PLIST:-"$job/ExportOptions.plist"}
    xcrun python3 - "$options" "${EXPORT_OPTIONS_PLIST:-}" "${EXPORT_METHOD:-app-store-connect}" <<'PY'
import plistlib
import sys
from pathlib import Path

path, supplied, method = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
if supplied:
    with path.open("rb") as source:
        options = plistlib.load(source)
    if options.get("destination", "export") != "export":
        sys.exit("本地 IPA 导出需要 destination=export。")
else:
    if method not in {"app-store-connect", "release-testing", "debugging", "enterprise"}:
        sys.exit("EXPORT_METHOD 无效，请检查 xcodebuild -help。")
    options = {"destination": "export", "method": method, "signingStyle": "automatic",
               "manageAppVersionAndBuildNumber": False}
    with path.open("wb") as target:
        plistlib.dump(options, target)
PY
    xcrun xcodebuild -exportArchive -archivePath "$archive" -exportPath "$job/ipa" \
      -exportOptionsPlist "$options" "${signing[@]}"
    shopt -s nullglob
    packages=("$job/ipa/"*.ipa)
    (( ${#packages[@]} > 0 )) || fail 'Xcode 导出结束，未找到 .ipa。'
    printf '%s\n' "${packages[@]}"
    ;;
esac
