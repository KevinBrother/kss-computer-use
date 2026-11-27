//! `kss-computer-use-client` — thin wrapper over `kss_computer_use::cli::client`.

fn main() -> std::process::ExitCode {
    kss_computer_use::cli::client::run(std::env::args().skip(1).collect())
}
