{
  description = "bjorn.now";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";
    # Has Hugo 0.152.2. Newer ones refuse to build the HTML content file
    # content/presentation/_index.html.
    nixpkgs-hugo.url = "github:NixOS/nixpkgs/nixos-25.11";
  };

  outputs =
    { nixpkgs, nixpkgs-hugo, ... }:
    let
      inherit (nixpkgs) lib;
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
      ];
      forAllSystems =
        f:
        lib.genAttrs systems (
          system: f nixpkgs.legacyPackages.${system} nixpkgs-hugo.legacyPackages.${system}.hugo
        );

      # What the Chromium that Playwright downloads links against. If it stops
      # starting after an upgrade, add the library its error names. ldd doesn't
      # go through nix-ld, so it lists these as missing even when they work.
      chromiumLibs =
        pkgs: with pkgs; [
          alsa-lib
          at-spi2-core
          cairo
          cups
          dbus
          expat
          glib
          libgbm
          libx11
          libxcb
          libxcomposite
          libxdamage
          libxext
          libxfixes
          libxkbcommon
          libxrandr
          nspr
          nss
          pango
          stdenv.cc.cc
          systemdLibs
        ];
    in
    {
      devShells = forAllSystems (
        pkgs: hugo: {
          # Only what the GitHub Actions build needs, to keep it quick
          ci = pkgs.mkShellNoCC { packages = [ hugo ]; };

          # Python packages come from uv.lock and the browser from Playwright,
          # so neither belongs here
          default = pkgs.mkShellNoCC (
            {
              packages = [
                hugo
                pkgs.gum
                pkgs.python313
                pkgs.rsync
                pkgs.uv
                pkgs.xan
              ];
              UV_PYTHON = "${pkgs.python313}/bin/python3";
              UV_PYTHON_DOWNLOADS = "never";
            }
            // lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
              # Python packages from PyPI expect a system libstdc++
              LD_LIBRARY_PATH = lib.makeLibraryPath [ pkgs.stdenv.cc.cc ];
              # Playwright installs its own browsers; on NixOS they start
              # through nix-ld (programs.nix-ld.enable), which looks here
              NIX_LD_LIBRARY_PATH = lib.makeLibraryPath (chromiumLibs pkgs);
            }
          );
        }
      );
    };
}
