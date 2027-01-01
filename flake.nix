{
  description = "Zenful nix-darwin system flake";
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    nix-darwin.url = "github:nix-darwin/nix-darwin/master";
    nix-darwin.inputs.nixpkgs.follows = "nixpkgs";
    # mac-app-util.url = "github:hraban/mac-app-util";

    claude-code.url = "github:sadjow/claude-code-nix";
    claude-code.inputs.nixpkgs.follows = "nixpkgs";

    # Codex CLI, same author: OpenAI's own release binary, so an update is never a local Rust build.
    codex-cli.url = "github:sadjow/codex-cli-nix";
    codex-cli.inputs.nixpkgs.follows = "nixpkgs";

    # Multi-account proxy for Claude Code/Codex; upstream ships its own flake.
    teamclaude.url = "github:KarpelesLab/teamclaude";
    teamclaude.inputs.nixpkgs.follows = "nixpkgs";


    # Pinned to the last nixpkgs rev Hydra actually built zed-editor for on
    # aarch64-darwin (2026-09-11, zed 1.19.2). Newer nixos-unstable revs change
    # zed's derivation hash without a darwin build in cache.nixos.org, which
    # turns every rebuild into a multi-hour local Rust compile. Drop this input
    # and go back to `pkgs.zed-editor` once darwin builds are cached again.
    nixpkgs-zed.url = "github:NixOS/nixpkgs/c320b9607c14419236aa9151a3d3a73e23bbd090";

    nix-homebrew.url = "github:zhaofengli/nix-homebrew";
    # nix-homebrew pins brew 7.0.11, but the auto-updated homebrew-core tap uses
    # `manifest_sha256` in bottle blocks (added in brew 7.0.14), which breaks
    # `brew bundle` on old brew. Used as nix-homebrew.package below; drop this
    # input (and that line) once nix-homebrew's own brew-src is >= 7.0.14.
    brew-src = {
      url = "github:Homebrew/brew/7.0.16";
      flake = false;
    };

    homebrew-core = {
      url = "github:homebrew/homebrew-core";
      flake = false;
    };
    homebrew-cask = {
      url = "github:homebrew/homebrew-cask";
      flake = false;
    };
    homebrew-boring-notch = {
      url = "github:TheBoredTeam/homebrew-boring-notch";
      flake = false;
    };
  };

  outputs =
    inputs@{
      self,
      nix-darwin,
      nixpkgs,
      nixpkgs-zed,
      claude-code,
      codex-cli,
      teamclaude,
      # mac-app-util,
      nix-homebrew,
      brew-src,
      homebrew-core,
      homebrew-cask,
      homebrew-boring-notch,
      ...
    }:
    let
      configuration =
        { pkgs, ... }:
        {
          # Allow unfree packages, such as obsidian
          nixpkgs.config.allowUnfree = true;

          # python fabric 3.2.3 pins invoke<3 and is marked broken now that
          # nixpkgs ships invoke 3 (https://github.com/fabric/fabric/issues/2376).
          # azure-cli depends on it. Only fabric's `fab` CLI host-parameterization
          # tests fail, so relax the pin and skip checks. Drop once fixed upstream.
          nixpkgs.overlays = [
            (final: prev: {
              pythonPackagesExtensions = prev.pythonPackagesExtensions ++ [
                (pyfinal: pyprev: {
                  fabric = pyprev.fabric.overridePythonAttrs (old: {
                    pythonRelaxDeps = (old.pythonRelaxDeps or [ ]) ++ [ "invoke" ];
                    doCheck = false;
                    meta = old.meta // { broken = false; };
                  });
                })
              ];
            })
          ];
          # List packages installed in system profile. To search by name, run:
          # $ nix-env -qaP | grep wget
          environment.systemPackages = [
            pkgs.actionlint
            # Browser automation CLI for agents (agent-browser skill). Its
            # Chrome for Testing lives outside nix in ~/.agent-browser; on a
            # fresh machine run `agent-browser install` once to fetch it.
            pkgs.agent-browser
            # `az self-test` (installCheckPhase) crashes with SIGABRT during
            # Python 3.14 interpreter shutdown on the macOS 27 beta — the check
            # passes functionally, only the exit aborts. The extension override
            # forces a local build (not cached), so we hit it. Skip the check.
            ((pkgs.azure-cli.withExtensions [
              (pkgs.azure-cli-extensions.containerapp.overridePythonAttrs (old: {
                pythonRelaxDeps = [ "kubernetes" ];
              }))
            ]).overrideAttrs (_: {
              doInstallCheck = false;
            }))
            pkgs.bun
            pkgs.cloudflared
            claude-code.packages.${pkgs.stdenv.hostPlatform.system}.default
            codex-cli.packages.${pkgs.stdenv.hostPlatform.system}.default
            teamclaude.packages.${pkgs.stdenv.hostPlatform.system}.default
            pkgs.opencode
            pkgs.cocoapods
            pkgs.ffmpeg-headless
            pkgs.rabbitmq-server
            # pkgs.rabbitmqadmin-ng  # 2.33.0 fails to build (aws-lc-sys AWS_LC_SYS_USE_SYSTEM); re-enable when fixed upstream
            (pkgs.callPackage ./pkgs/remindctl.nix { })
            # Android USB tethering driver; `tether` (bin/tether) wraps it.
            (pkgs.callPackage ./pkgs/tetherkit.nix { })
            pkgs.ruff
            pkgs.dioxus-cli
            pkgs.doctl
            pkgs.fzf
            pkgs.gh
            pkgs.google-cloud-sdk
            pkgs.t3code
            pkgs.gws
            # Official prebuilt app; nixpkgs' herdr-desktop is too old for
            # herdr-t3. See pkgs/herdr-desktop.nix for when to drop it.
            (pkgs.callPackage ./pkgs/herdr-desktop.nix { })
            # herdr-desktop bundles herdr-core but doesn't put `hc` on PATH; the
            # Herdr phone app SSHes in and runs `hc`, so it must be on PATH.
            pkgs.herdr-core
            pkgs.ghostty-bin
            pkgs.iterm2
            pkgs.jq
            # pkgs.kubectl
            # pkgs.minikube
            pkgs.maccy
            pkgs.neovim
            pkgs.nix-zsh-completions
            pkgs.nixfmt
            pkgs.nodejs_24
            pkgs.oh-my-posh
            pkgs.pango
            pkgs.pnpm
            pkgs.postgresql_18
            pkgs.pi-coding-agent
            pkgs.rustup
            # rustlings 6.5.0's integration tests look for a file missing in the nix build sandbox (Dec 2026); the tool works.
            (pkgs.rustlings.overrideAttrs { doCheck = false; })
            pkgs.smartmontools
            pkgs.tree
            pkgs.twilio-cli
            pkgs.hoppscotch
            pkgs.uv
            pkgs.vlc-bin
            pkgs.websocat
            pkgs.yarn
            pkgs.zoxide
            nixpkgs-zed.legacyPackages.${pkgs.stdenv.hostPlatform.system}.zed-editor
          ];

          environment.variables = {
            EDITOR = "zeditor --wait";
            VISUAL = "zeditor --wait";
            RABBITMQ_BASE = "$HOME/.rabbitmq";
            RABBITMQ_MNESIA_BASE = "$HOME/.rabbitmq/mnesia";
            RABBITMQ_LOG_BASE = "$HOME/.rabbitmq/log";
            RABBITMQ_PID_FILE = "$HOME/.rabbitmq/rabbitmq.pid";
          };

          # Touch ID for sudo (writes /etc/pam.d/sudo_local, survives macOS updates)
          security.pam.services.sudo_local.touchIdAuth = true;

          # Necessary for using flakes on this system.
          nix.settings.experimental-features = "nix-command flakes";

          # Extra binary caches
          nix.settings.substituters = [
            "https://nix-community.cachix.org"
          ];
          nix.settings.trusted-public-keys = [
            "nix-community.cachix.org-1:mB9FSh9qf2dCimDSUo8Zy7bkq5CX+/rkCWyvRCYg3Fs="
          ];

          # Garbage collection — weekly on Saturday at 3 AM, keep last 7 days
          nix.gc = {
            automatic = true;
            interval = { Weekday = 6; Hour = 3; Minute = 0; };
            options = "--delete-older-than 7d";
          };

          # Store optimisation — deduplicate identical files weekly
          nix.optimise = {
            automatic = true;
            interval = { Weekday = 6; Hour = 4; Minute = 0; };
          };

          # Daily auto-update: nix flake update + darwin-rebuild switch
          # Runs at 09:00; launchd fires a missed run once on wake if the Mac
          # was asleep (not if it was powered off).
          launchd.daemons.dotfiles-auto-update = {
            serviceConfig = {
              # Activation needs Full Disk Access to update /Applications/Nix Apps.
              # TCC attributes it to the job's main process, so keep Apple's
              # /bin/bash as the parent (no `exec`, which would hand it to the nix
              # store bash) and grant /bin/bash Full Disk Access in System Settings.
              ProgramArguments = [
                "/bin/bash"
                "-c"
                "/bin/wait4path /nix/store && ${pkgs.writeShellScript "dotfiles-auto-update" ''
                  export PATH=/run/current-system/sw/bin:/usr/bin:/bin:/usr/sbin:/sbin
                  # The daemon runs as root, and libgit2 refuses to open a repo owned
                  # by another user unless SUDO_UID matches the owner. Mimic an
                  # interactive `sudo darwin-rebuild` so the git+file flake input opens.
                  export SUDO_USER=bhuvansa
                  export SUDO_UID=$(id -u bhuvansa)
                  cd /Users/bhuvansa/.dotfiles || exit 1
                  /run/current-system/sw/bin/nix flake update
                  chown bhuvansa:staff flake.lock
                  /run/current-system/sw/bin/darwin-rebuild switch --flake /Users/bhuvansa/.dotfiles#m5pro
                ''}; exit $?"
              ];
              StartCalendarInterval = [ { Hour = 9; Minute = 0; } ];
              RunAtLoad = false;
              StandardOutPath = "/var/log/dotfiles-auto-update.log";
              StandardErrorPath = "/var/log/dotfiles-auto-update.log";
            };
          };

          # Herdr customizations (configs/herdr/apply.py): my mods (bg-hold,
          # settle-park, pr-index) and small edits to the herdr-t3 layout's mods. Reinstalling
          # herdr-t3 overwrites those files; this agent watches them and re-applies
          # within seconds. apply.py is idempotent and does nothing without Herdr.
          launchd.user.agents.herdr-customs = {
            serviceConfig = {
              ProgramArguments = [
                "${pkgs.python3}/bin/python3"
                "/Users/bhuvansa/.dotfiles/configs/herdr/apply.py"
              ];
              WatchPaths = map (p: "/Users/bhuvansa/.config/herdr-app/" + p) [
                "mods"
                "layouts"
                "layouts/herdr-t3.json"
                "mods/t3-agents"
                "mods/t3-agents/tree.js"
                "mods/t3-agents/main.js"
                "mods/t3-agents/rows.js"
                "mods/t3-inbox"
                "mods/t3-inbox/tree.js"
                "mods/t3-inbox/main.js"
                "mods/t3-inbox/row-model.js"
                "mods/t3-menu"
                "mods/t3-menu/tree.js"
                "mods/t3-menu/main.js"
                "mods/t3-tabs/tree.js"
                "mods/t3-pane/tree.js"
                "mods/t3-picker/tree.js"
                "mods/t3-actions/tree.js"
                "mods/t3-inbox/row-view.js"
                "mods/t3-inbox/filter.js"
                "mods/t3-inbox/list-view.js"
                "mods/t3-inbox/drag.js"
                "mods/t3-picker"
                "mods/t3-picker/main.js"
              ];
              RunAtLoad = true;
              StandardOutPath = "/Users/bhuvansa/.config/herdr-app-customs.log";
              StandardErrorPath = "/Users/bhuvansa/.config/herdr-app-customs.log";
            };
          };

          # Every 10 min: close processes agents left behind (session gone, idle, nobody connected:
          # browsers, Blender, ffmpeg, Python, dev servers) and, every 6 h or when disk runs low,
          # delete Claude scratch/temp folders untouched for 3 days. See bin/agent-reaper.
          launchd.user.agents.agent-reaper = {
            serviceConfig = {
              ProgramArguments = [
                "${pkgs.python3}/bin/python3"
                "/Users/bhuvansa/.dotfiles/bin/agent-reaper"
              ];
              StartInterval = 600;
              RunAtLoad = true;
              Nice = 10;
              ProcessType = "Background";
              StandardOutPath = "/Users/bhuvansa/Library/Logs/agent-reaper.log";
              StandardErrorPath = "/Users/bhuvansa/Library/Logs/agent-reaper.log";
            };
          };

          # Font configuration
          fonts = {
            packages = [
              pkgs.nerd-fonts.agave
            ];
          };

          programs.zsh = {
            enable = true;
            interactiveShellInit = ''
              source $HOME/.dotfiles/configs/zsh/.zshrc
            '';
          };

          homebrew = {
            enable = true;
            brews = [
              "mas"
              "mole"
            ];
            casks = [
              "batfi"
              "orbstack"
              "google-chrome"
              "karabiner-elements"
              "requestly"
              "libreoffice"
              "stats" # menu bar monitor; trimmed to Sensors -> fan RPM only
              # Blender from its official build: nixpkgs builds jolt-physics against the macOS 14.4 SDK, and
              # Jolt 5.6 needs 15's Metal API (MTLPipelineOptionBindingInfo), so blender stopped building (Dec 2026).
              "blender"
              # Dynamic Island-style notch app. Third-party tap, so brew needs explicit trust; scoped to this cask.
              {
                name = "theboredteam/boring-notch/boring-notch";
                trusted = true;
              }
            ];
            masApps = {
              # "Dropover" = 1355679052;
            };
            onActivation.cleanup = "zap";
            onActivation.autoUpdate = true;
            onActivation.upgrade = true;
          };

          # Set Git commit hash for darwin-version.
          system.configurationRevision = self.rev or self.dirtyRev or null;

          # Used for backwards compatibility, please read the changelog before changing.
          # $ darwin-rebuild changelog
          system.stateVersion = 6;

          system.defaults = {
            dock.autohide = true;
            dock.autohide-delay = 0.0;
            dock.autohide-time-modifier = 0.0;
            dock.mru-spaces = false;
            dock.orientation = "right";
            dock.persistent-apps = [
              "/Applications/Nix Apps/Zed.app"
            ];
            NSGlobalDomain."AppleSpacesSwitchOnActivate" = false;

            # Tap to click (built-in + Bluetooth trackpad, plus global tap behavior)
            trackpad.Clicking = true;
            NSGlobalDomain."com.apple.mouse.tapBehavior" = 1;

            menuExtraClock = {
              ShowSeconds = true;
            };

            # Agent host: an unattended macOS install reboots the Mac and kills
            # every running agent (27.3 did this on 2026-12-14). Updates still
            # download; install them by hand. Security responses (Critical/
            # ConfigData) stay on — they don't force a restart.
            SoftwareUpdate.AutomaticallyInstallMacOSUpdates = false;
          };

          # The platform the configuration will be used on.
          nixpkgs.hostPlatform = "aarch64-darwin";
          system.primaryUser = "bhuvansa";

          # Tap to click also needs the per-host (ByHost) global key, which
          # system.defaults can't write. macOS only applies trackpad prefs to
          # the driver at login, so a logout is needed after the first switch.
          #
          # Night Shift: sunset-to-sunrise schedule at the warmest temperature.
          # It lives in root's CoreBrightness plist keyed by user UUID, which
          # system.defaults can't reach; nightlight sets it via the private API
          # (applies live, no logout).
          #
          # Agent host power (AC only; battery keeps macOS defaults): the display
          # turns off after 10 min but the system never idle-sleeps, so agents
          # spawned from the phone keep running. A closed lid still sleeps.
          # nix-darwin's power.sleep.* uses systemsetup, which sets both power
          # sources, hence raw pmset -c. The screen still locks when the display
          # turns off; that doesn't pause processes.
          system.activationScripts.postActivation.text = ''
            pmset -c sleep 0 displaysleep 10 disksleep 0 womp 1 tcpkeepalive 1
            pmset -a ttyskeepawake 1
            sudo -u bhuvansa defaults -currentHost write NSGlobalDomain com.apple.mouse.tapBehavior -int 1
            sudo -u bhuvansa ${pkgs.nightlight}/bin/nightlight schedule start
            sudo -u bhuvansa ${pkgs.nightlight}/bin/nightlight temp 100
            sudo -u bhuvansa ${pkgs.python3}/bin/python3 /Users/bhuvansa/.dotfiles/configs/herdr/apply.py || true
          '';
        };
    in
    {
      # Build darwin flake using:
      # $ darwin-rebuild build --flake .#simple
      darwinConfigurations."m5pro" = nix-darwin.lib.darwinSystem {
        modules = [
          configuration
          # mac-app-util.darwinModules.default
          nix-homebrew.darwinModules.nix-homebrew
          {
            nix-homebrew = {
              enable = true;
              package = brew-src // {
                name = "brew-7.0.16";
                version = "7.0.16";
              };
              # enableRosetta = true;
              user = "bhuvansa";
              taps = {
                "homebrew/homebrew-core" = homebrew-core;
                "homebrew/homebrew-cask" = homebrew-cask;
                "theboredteam/homebrew-boring-notch" = homebrew-boring-notch;
              };
              mutableTaps = false;
            };
          }
          (
            { config, ... }:
            {
              homebrew.taps = builtins.attrNames config.nix-homebrew.taps;
            }
          )
        ];
      };

      # Expose the package set, including overlays, for convenience.
      darwinPackages = self.darwinConfigurations."m5pro".pkgs;
    };
}
