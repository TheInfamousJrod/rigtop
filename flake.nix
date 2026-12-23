{
  description = "RigTop: single-screen, read-only Linux terminal monitor for multi-GPU rigs";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in {
      packages = forAllSystems (pkgs: rec {
        rigtop = pkgs.python3Packages.buildPythonApplication {
          pname = "rigtop";
          version = "1.2.0";
          pyproject = true;
          src = ./.;
          build-system = [ pkgs.python3Packages.setuptools ];
          dependencies = [ pkgs.python3Packages.psutil ];
          doCheck = true;
          checkPhase = ''
            python3 -m unittest discover -s tests -v
          '';
          postInstall = ''
            install -Dm644 packaging/rigtop.1 $out/share/man/man1/rigtop.1
          '';
          meta = with pkgs.lib; {
            description = "Single-screen, read-only Linux terminal monitor for multi-GPU rigs";
            homepage = "https://github.com/TheInfamousJrod/rigtop";
            license = licenses.asl20;
            platforms = platforms.linux;
            mainProgram = "rigtop";
          };
        };
        default = rigtop;
      });

      apps = forAllSystems (pkgs: {
        default = {
          type = "app";
          program = "${self.packages.${pkgs.system}.rigtop}/bin/rigtop";
        };
      });
    };
}
