{
  lib,
  stdenv,
  fetchFromGitHub,
  cmake,
  pkg-config,
  libusb1,
}:

# Android USB tethering for macOS (user-space RNDIS driver, no kext). CLI only,
# on purpose: the GUI installs a permanent root helper whose installer fails on
# macOS 27 and chowns all of /Library/PrivilegedHelperTools (upstream #7, #11).
stdenv.mkDerivation (finalAttrs: {
  pname = "tetherkit-cli";
  version = "0.1.5";

  src = fetchFromGitHub {
    owner = "XiaoMiku01";
    repo = "TetherKit";
    tag = "v${finalAttrs.version}";
    hash = "sha256-IlfLcDBFZAYjcRN9WluPIQe13SyZik2AeNNWhrC9LoY=";
  };

  nativeBuildInputs = [
    cmake
    pkg-config
  ];
  buildInputs = [ libusb1 ];

  cmakeFlags = [
    (lib.cmakeBool "TETHERKIT_BUILD_TESTS" finalAttrs.finalPackage.doCheck)
    (lib.cmakeBool "TETHERKIT_BUILD_BENCHMARKS" false)
    (lib.cmakeBool "TETHERKIT_BUILD_SHARED_LIB" false)
  ];

  doCheck = true;

  meta = {
    description = "User-space RNDIS driver for Android USB tethering on macOS";
    homepage = "https://github.com/XiaoMiku01/TetherKit";
    license = lib.licenses.mit;
    mainProgram = "tetherkit-cli";
    platforms = lib.platforms.darwin;
  };
})
