//! Command-line front ends. Each role is a library function so the
//! separate `kss-computer-use-host` / `kss-computer-use-client` binaries and the
//! all-in-one `kss-computer-use` binary share exactly one implementation.
//!
//! Roles are compiled in by cargo feature (`host`, `client`; both default).

#[cfg(feature = "client")]
pub mod client;
#[cfg(feature = "host")]
pub mod host;

use std::process::ExitCode;

/// Facts about this process, not guesses based on the executable's directory.
/// Custom Cargo profiles can override debug assertions independently of opt-level.
pub fn build_identity() -> serde_json::Value {
    let executable = std::env::current_exe().ok();
    serde_json::json!({
        "executable": executable.as_deref().and_then(std::path::Path::to_str),
        "package_version": env!("CARGO_PKG_VERSION"),
        "debug_assertions": cfg!(debug_assertions),
        "os": std::env::consts::OS,
        "arch": std::env::consts::ARCH,
    })
}

/// Dispatch for the all-in-one `kss-computer-use` binary.
///
/// * `kss-computer-use-client[.exe]` as argv[0] -> client (compat symlink/copy)
/// * `kss-computer-use connect ...`  / `kss-computer-use client ...` -> client
/// * `kss-computer-use serve ...`    / `kss-computer-use host ...`   -> host
/// * anything else (incl. no args) is passed to host unchanged, so the
///   host's owned stdio child (spawned via `current_exe()` without a
///   subcommand) keeps working.
pub fn run_all_in_one(argv0: &str, args: Vec<String>) -> ExitCode {
    let stem = std::path::Path::new(argv0)
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("");
    if stem == "kss-computer-use-client" {
        return role_client(args);
    }
    match args.first().map(String::as_str) {
        Some("connect") | Some("client") => role_client(args[1..].to_vec()),
        Some("serve") | Some("host") => role_host(args[1..].to_vec()),
        Some("help") => {
            print!("{}", overview());
            ExitCode::SUCCESS
        }
        Some("--help") | Some("-h") if args.len() == 1 => {
            print!("{}", overview());
            ExitCode::SUCCESS
        }
        _ => role_host(args),
    }
}

fn overview() -> String {
    format!(
        "kss-computer-use {}\n\
         Computer-use MCP runtime (all-in-one).\n\
         \n\
         USAGE:\n\
         \x20   kss-computer-use [serve] [HOST OPTIONS]    Serve MCP over stdio / listeners (local use)\n\
         \x20   kss-computer-use connect [CLIENT OPTIONS]  stdio MCP bridge to a remote TLS host\n\
         \x20   kss-computer-use serve --help              Host options\n\
         \x20   kss-computer-use connect --help            Client options\n\
         \n\
         Local agent on the same machine: run `kss-computer-use` with no arguments.\n\
         Roles compiled into this build: {}\n",
        env!("CARGO_PKG_VERSION"),
        roles()
    )
}

fn roles() -> &'static str {
    match (cfg!(feature = "host"), cfg!(feature = "client")) {
        (true, true) => "host, client",
        (true, false) => "host",
        (false, true) => "client",
        (false, false) => "none",
    }
}

#[cfg(feature = "host")]
fn role_host(args: Vec<String>) -> ExitCode {
    host::run(args)
}
#[cfg(not(feature = "host"))]
fn role_host(_args: Vec<String>) -> ExitCode {
    eprintln!("kss-computer-use: this build has no host role (rebuild with --features host)");
    ExitCode::from(2)
}

#[cfg(feature = "client")]
fn role_client(args: Vec<String>) -> ExitCode {
    client::run(args)
}
#[cfg(not(feature = "client"))]
fn role_client(_args: Vec<String>) -> ExitCode {
    eprintln!("kss-computer-use: this build has no client role (rebuild with --features client)");
    ExitCode::from(2)
}
