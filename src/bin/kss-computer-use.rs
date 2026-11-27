//! `kss-computer-use` — all-in-one binary: host and client roles in one executable.
//! See `kss_computer_use::cli` for dispatch rules.

fn main() -> std::process::ExitCode {
    let mut it = std::env::args();
    let argv0 = it.next().unwrap_or_default();
    kss_computer_use::cli::run_all_in_one(&argv0, it.collect())
}
