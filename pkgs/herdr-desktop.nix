{
  lib,
  stdenvNoCC,
  fetchurl,
}:

# Herdr's official signed macOS build, used instead of nixpkgs' herdr-desktop
# while nixpkgs lags behind (0.1.15; herdr-t3 needs >= 0.1.16). Drop this file
# and go back to `pkgs.herdr-desktop` once nixpkgs has a version at least this
# new (https://github.com/NixOS/nixpkgs/pull/595558).
#
# Bump: read https://releases.herdr.dev/app/latest.json, take the
# macos-aarch64 url + sha256, and convert the hash with
# `nix hash convert --hash-algo sha256 --to sri <hex>`.
#
# The app needs herdr-core >= core_min from that manifest (0.1.11 for 0.1.18);
# it finds `hc` on PATH, so keep pkgs.herdr-core in systemPackages.
stdenvNoCC.mkDerivation (finalAttrs: {
  pname = "herdr-desktop";
  version = "0.1.18";

  src = fetchurl {
    url = "https://releases.herdr.dev/app/${finalAttrs.version}/herdr-app-macos-aarch64.tar.gz";
    hash = "sha256-/WRrSm2yw+m0cAvn0QFTRAy3mclgsILUq2Cl/WP5Nyo=";
  };

  sourceRoot = ".";

  # Signed by the Herdr developer (team 2W9652Q7QR); any fixup that rewrites
  # the binary would invalidate the signature.
  dontFixup = true;

  installPhase = ''
    runHook preInstall
    mkdir -p $out/Applications $out/bin
    cp -R Herdr.app $out/Applications/
    ln -s $out/Applications/Herdr.app/Contents/MacOS/Herdr $out/bin/herdr-app
    runHook postInstall
  '';

  meta = {
    description = "Desktop app for persistent terminals and coding agents";
    homepage = "https://herdr.dev";
    license = lib.licenses.asl20;
    mainProgram = "herdr-app";
    platforms = [ "aarch64-darwin" ];
    sourceProvenance = [ lib.sourceTypes.binaryNativeCode ];
  };
})
