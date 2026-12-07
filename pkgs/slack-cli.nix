{
  lib,
  stdenvNoCC,
  fetchurl,
}:

# Slack's official CLI (slackapi/slack-cli). nixpkgs' `slack-cli` is an
# unrelated bash wrapper (rockymadden/slack-cli), so we package the prebuilt
# release that https://downloads.slack-edge.com/slack-cli/install.sh fetches.
# Bump: latest version is in https://docs.slack.dev/tools/metadata.json, then
# `nix store prefetch-file` the tarball for the new hash.
stdenvNoCC.mkDerivation (finalAttrs: {
  pname = "slack-cli";
  version = "4.14.0";

  src = fetchurl {
    url = "https://downloads.slack-edge.com/slack-cli/slack_cli_${finalAttrs.version}_macOS_arm64.tar.gz";
    hash = "sha256-uTgGFmxmzvqMs8gULPH6l4iPR/zkOfg2dqioCRvU/tw=";
  };

  # Tarball holds ./bin/slack with no top-level directory.
  sourceRoot = ".";

  # Prebuilt, signed binary — stripping would invalidate the signature.
  dontStrip = true;

  installPhase = ''
    runHook preInstall
    install -Dm755 bin/slack $out/bin/slack
    runHook postInstall
  '';

  meta = {
    description = "Slack's official CLI for building Slack apps";
    homepage = "https://github.com/slackapi/slack-cli";
    license = lib.licenses.asl20;
    mainProgram = "slack";
    platforms = [ "aarch64-darwin" ];
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
  };
})
