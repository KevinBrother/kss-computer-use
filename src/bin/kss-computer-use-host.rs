//! `kss-computer-use-host` — thin wrapper over `kss_computer_use::cli::host`.

fn main() -> std::process::ExitCode {
    kss_computer_use::cli::host::run(std::env::args().skip(1).collect())
}
