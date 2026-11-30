//! `kss-computer-use-host` CLI — MCP server exposing the computer-use Runtime.
//!
//! Default mode is stdio (newline-delimited JSON-RPC MCP). An optional
//! loopback-only, token-authenticated TCP mode exists for interactive
//! Windows test sessions (`--listen 127.0.0.1:PORT --token-file PATH`).
//!
//! stdout carries protocol frames ONLY. All diagnostics go to stderr and
//! never contain tokens or image data.

use std::process::ExitCode;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;

use crate::feedback::FeedbackConfig;
use crate::mcp::backend_factory::BackendFactory;
use crate::mcp::hotkey;
use crate::mcp::lock;
use crate::mcp::remote::host as remote_host;
use crate::mcp::stdio;
use crate::mcp::tcp;
use crate::mcp::worker::Worker;
use crate::runtime::tool_definitions;

const VERSION: &str = env!("CARGO_PKG_VERSION");

/// Entry point; `args` excludes the program name (and any subcommand).
pub fn run(args: Vec<String>) -> ExitCode {
    let options = match Options::parse(&args) {
        Ok(o) => o,
        Err(e) => {
            eprintln!("kss-computer-use-host: {e}");
            eprintln!("try --help");
            return ExitCode::from(2);
        }
    };

    match options.mode {
        Mode::Help => {
            print!("{}", help_text());
            ExitCode::SUCCESS
        }
        Mode::Version => {
            println!("kss-computer-use-host {VERSION}");
            ExitCode::SUCCESS
        }
        Mode::Describe {
            mock_backend,
            feedback,
        } => {
            print_describe(mock_backend, feedback);
            ExitCode::SUCCESS
        }
        Mode::Serve {
            listen,
            token_file,
            mock_backend,
            feedback,
        } => serve(listen, token_file, mock_backend, feedback),
        Mode::ServeRemote(remote) => serve_remote(remote),
    }
}

enum Mode {
    Help,
    Version,
    Describe {
        mock_backend: bool,
        feedback: FeedbackConfig,
    },
    Serve {
        listen: Option<std::net::SocketAddr>,
        token_file: Option<std::path::PathBuf>,
        mock_backend: bool,
        feedback: FeedbackConfig,
    },
    /// Direct TLS remote mode: TLS + token supervisor spawning the SAME
    /// executable in stdio mode per authenticated connection.
    ServeRemote(remote_host::RemoteArgs),
}

struct Options {
    mode: Mode,
}

impl Options {
    fn parse(args: &[String]) -> Result<Self, String> {
        if args.iter().any(|a| a == "--help" || a == "-h") {
            return Ok(Options { mode: Mode::Help });
        }
        if args.iter().any(|a| a == "--version" || a == "-V") {
            return Ok(Options {
                mode: Mode::Version,
            });
        }
        // Explicit diagnostic mock backend: ONLY when the operator passed
        // the flag themselves. Never a fallback from native errors.
        let mock_backend = args.iter().any(|a| a == "--mock-backend");
        let describe = args.iter().any(|a| a == "--describe");
        let mut feedback = FeedbackConfig::default();

        let mut listen = None;
        let mut token_file = None;
        let mut remote_listen: Option<std::net::SocketAddr> = None;
        let mut tls_cert = None;
        let mut tls_key = None;
        let mut log_file = None;
        let mut i = 0;
        while i < args.len() {
            match args[i].as_str() {
                "--listen" => {
                    let value = args
                        .get(i + 1)
                        .ok_or("--listen requires a 127.0.0.1:PORT argument")?;
                    let addr = tcp::ensure_loopback(value).map_err(|e| e.to_string())?;
                    listen = Some(addr);
                    i += 2;
                }
                "--remote-listen" => {
                    let value = args
                        .get(i + 1)
                        .ok_or("--remote-listen requires an IP:PORT argument")?;
                    let addr: std::net::SocketAddr = value.parse().map_err(|_| {
                        format!("--remote-listen value {value:?} is not a valid IP:PORT")
                    })?;
                    remote_listen = Some(addr);
                    i += 2;
                }
                "--tls-cert" => {
                    tls_cert = Some(std::path::PathBuf::from(
                        args.get(i + 1)
                            .ok_or("--tls-cert requires a PATH argument")?,
                    ));
                    i += 2;
                }
                "--tls-key" => {
                    tls_key = Some(std::path::PathBuf::from(
                        args.get(i + 1)
                            .ok_or("--tls-key requires a PATH argument")?,
                    ));
                    i += 2;
                }
                "--log-file" => {
                    log_file = Some(std::path::PathBuf::from(
                        args.get(i + 1)
                            .ok_or("--log-file requires a PATH argument")?,
                    ));
                    i += 2;
                }
                "--token-file" => {
                    let value = args
                        .get(i + 1)
                        .ok_or("--token-file requires a PATH argument")?;
                    token_file = Some(std::path::PathBuf::from(value));
                    i += 2;
                }
                "--desktop-feedback" | "--feedback-accent" | "--feedback-label" => {
                    let flag = &args[i];
                    let value = args
                        .get(i + 1)
                        .ok_or_else(|| format!("{flag} requires a value"))?;
                    match flag.as_str() {
                        "--desktop-feedback" => feedback.executable = Some(value.into()),
                        "--feedback-accent" => feedback.accent = Some(value.clone()),
                        _ => feedback.label = Some(value.clone()),
                    }
                    i += 2;
                }
                "--mock-backend" | "--describe" => {
                    i += 1;
                }
                other => return Err(format!("unknown argument: {other}")),
            }
        }

        feedback.validate().map_err(|e| e.to_string())?;
        if describe {
            return Ok(Options {
                mode: Mode::Describe {
                    mock_backend,
                    feedback,
                },
            });
        }

        // Fail closed on ANY inconsistent combination.
        let tls_used = tls_cert.is_some() || tls_key.is_some() || log_file.is_some();
        match (remote_listen, listen, tls_cert, tls_key, token_file) {
            (Some(addr), None, Some(cert), Some(key), Some(token)) => Ok(Options {
                mode: Mode::ServeRemote(remote_host::RemoteArgs {
                    listen: addr,
                    tls_cert: cert,
                    tls_key: key,
                    token_file: token,
                    log_file,
                    mock_backend,
                    feedback,
                }),
            }),
            (Some(_), Some(_), _, _, _) => {
                Err("--remote-listen cannot be combined with --listen".into())
            }
            (Some(_), None, _, _, _) => {
                Err("--remote-listen requires --tls-cert, --tls-key and --token-file".into())
            }
            (None, _, _, _, _) if tls_used => {
                Err("--tls-cert/--tls-key/--log-file require --remote-listen".into())
            }
            (None, l, c, k, t) => match (l, t) {
                _ if c.is_some() || k.is_some() => unreachable!("covered by tls_used guard"),
                (Some(_), None) => Err("--listen requires --token-file".into()),
                (None, Some(_)) => Err("--token-file requires --listen".into()),
                (l, t) => Ok(Options {
                    mode: Mode::Serve {
                        listen: l,
                        token_file: t,
                        mock_backend,
                        feedback,
                    },
                }),
            },
        }
    }
}

/// Direct TLS remote mode: redirect stderr to --log-file when given, then
/// run the supervisor. NO desktop lock / worker / hotkey is created here:
/// the per-connection stdio child owns all of that (spawned strictly after
/// TLS + token authentication).
fn serve_remote(args: remote_host::RemoteArgs) -> ExitCode {
    let _log_guard = match &args.log_file {
        Some(path) => match redirect_stderr(path) {
            Ok(g) => Some(g),
            Err(e) => {
                eprintln!(
                    "[kss-computer-use-host] cannot open --log-file {}: {e}",
                    path.display()
                );
                return ExitCode::from(2);
            }
        },
        None => None,
    };
    let shutdown_flag = Arc::new(AtomicBool::new(false));
    install_signal_handlers(&shutdown_flag);
    match remote_host::run(args, shutdown_flag) {
        Ok(()) => {
            eprintln!("[kss-computer-use-host] remote listener stopped");
            ExitCode::SUCCESS
        }
        Err(e) => {
            eprintln!("[kss-computer-use-host] remote transport failed: {e}");
            ExitCode::from(6)
        }
    }
}

/// Redirect stderr into `path` (append). Returns the original stderr fd so
/// the process keeps a handle; diagnostics (never tokens) go to the file.
#[cfg(unix)]
fn redirect_stderr(path: &std::path::Path) -> std::io::Result<std::fs::File> {
    use std::os::unix::io::AsRawFd;
    let file = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(path)?;
    extern "C" {
        fn dup2(oldfd: i32, newfd: i32) -> i32;
    }
    if unsafe { dup2(file.as_raw_fd(), 2) } < 0 {
        return Err(std::io::Error::last_os_error());
    }
    // Keep the file descriptor alive for the process lifetime.
    Ok(file)
}

#[cfg(windows)]
fn redirect_stderr(path: &std::path::Path) -> std::io::Result<std::fs::File> {
    // Windows: reopening the std handle is enough for `eprintln!` (it goes
    // through the process std handles).
    use std::os::windows::io::AsRawHandle;
    let file = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(path)?;
    extern "system" {
        fn SetStdHandle(std_handle: u32, handle: *mut core::ffi::c_void) -> i32;
    }
    const STD_ERROR_HANDLE: u32 = -12i32 as u32;
    if unsafe { SetStdHandle(STD_ERROR_HANDLE, file.as_raw_handle() as *mut _) } == 0 {
        return Err(std::io::Error::last_os_error());
    }
    // Duplicate handle semantics are not needed here; the file stays open
    // for the process lifetime (returned to the caller to hold).
    Ok(file)
}

fn slow_build_warning(debug_assertions: bool, mock_backend: bool) -> Option<&'static str> {
    (debug_assertions && !mock_backend).then_some(
        "[kss-computer-use-host] WARNING: debug assertions are enabled; observe may be slow. \
         For performance runs use cargo build --release --bin kss-computer-use and check --describe.",
    )
}

fn serve(
    listen: Option<std::net::SocketAddr>,
    token_file: Option<std::path::PathBuf>,
    mock_backend: bool,
    feedback: FeedbackConfig,
) -> ExitCode {
    if let Some(message) = slow_build_warning(cfg!(debug_assertions), mock_backend) {
        eprintln!("{message}");
    }
    // 1. Cross-process desktop writer exclusion BEFORE any backend work.
    //    Contention yields a clean diagnostic; no input is ever injected.
    //    In explicit mock mode no real desktop input is possible, so the
    //    real writer lock / hotkey are skipped — and that is said out loud.
    let factory = if mock_backend {
        eprintln!(
            "[kss-computer-use-host] MOCK BACKEND (--mock-backend): diagnostics only; \
             no real capture, no input injection, no desktop writer lock, no hotkey"
        );
        BackendFactory::Mock
    } else {
        match lock::acquire() {
            Ok(l) => {
                eprintln!(
                    "[kss-computer-use-host] acquired desktop writer authority: {}",
                    l.diagnostic()
                );
                #[cfg(target_os = "linux")]
                let lease = match l.x11_lease() {
                    Ok(lease) => lease,
                    Err(e) => {
                        eprintln!(
                            "{}",
                            serde_json::json!({"error": {
                                "code": "lease_unavailable", "message": e.to_string()
                            }})
                        );
                        return ExitCode::from(3);
                    }
                };
                // Neither return nor unwinding may release authority while
                // an abandoned native thread could still be running. X11's
                // watcher and the native token both enforce permanent loss.
                std::mem::forget(l);
                BackendFactory::Desktop {
                    #[cfg(target_os = "linux")]
                    lease,
                }
            }
            Err(e) => {
                let code = match &e {
                    lock::LockError::Contended => "lease_conflict",
                    lock::LockError::Unavailable(_) => "lease_unavailable",
                };
                eprintln!(
                    "{}",
                    serde_json::json!({"error": {"code": code, "message": e.to_string()}})
                );
                return ExitCode::from(3);
            }
        }
    };

    // 2. Shared shutdown flag: signals set it; the hotkey watcher sets it too.
    let shutdown_flag = Arc::new(AtomicBool::new(false));
    install_signal_handlers(&shutdown_flag);

    // 3. Construct backend resources on the native thread. On Linux the
    // factory carries verified X11 authority, never an environment token.

    let worker = match Worker::start_with_feedback_shutdown(
        factory,
        feedback,
        shutdown_flag.clone(),
    ) {
        Ok(w) => w,
        Err(e) => {
            let no_input = e.initialization_no_input();
            eprintln!(
                "{}",
                serde_json::json!({"error": {
                    "code": if no_input { "initialization_failed" } else { "initialization_unknown" },
                    "message": e.to_string(),
                    "input_outcome": if no_input { "not_started" } else { "unknown" },
                    "cleanup_outcome": if no_input { "not_needed" } else { "unknown" }
                }})
            );
            // Only a positively confirmed setup failure can avoid remote
            // quarantine. Timeout, panic, or ambiguous teardown stay 4.
            return ExitCode::from(if no_input { 9 } else { 4 });
        }
    };
    let cancel = worker.cancel_handle();

    // 4. Emergency hotkey: best effort, honestly reported. The hotkey sets
    //    its own flag; a watcher folds that into worker cancel + shutdown.
    //    If arming fails we say so on stderr and in --describe; EOF alone is
    //    NOT represented as a local emergency stop. Mock mode injects no
    //    real input, so no hotkey is armed there (reported, not hidden).
    let hotkey_flag = Arc::new(AtomicBool::new(false));
    let hotkey_guard = if mock_backend {
        None
    } else {
        let guard = hotkey::arm(Arc::clone(&hotkey_flag));
        let hotkey_status = guard.status().describe();
        if guard.status().is_armed() {
            eprintln!("[kss-computer-use-host] {hotkey_status}");
        } else {
            eprintln!("[kss-computer-use-host] WARNING: {hotkey_status}");
            eprintln!(
                "[kss-computer-use-host] without the hotkey, local emergency stop relies on \
                 Ctrl+C (SIGINT) in this terminal or closing the MCP client; remote \
                 CLI Ctrl+C is NOT a local emergency stop"
            );
        }
        Some(guard)
    };
    let _ = &hotkey_guard;

    // Hotkey watcher: fold hotkey presses into cancel + shutdown.
    {
        let shutdown_flag = Arc::clone(&shutdown_flag);
        let cancel = cancel.clone();
        let hotkey_flag = Arc::clone(&hotkey_flag);
        std::thread::Builder::new()
            .name("computer-hotkey-watch".into())
            .spawn(move || loop {
                if hotkey_flag.load(Ordering::SeqCst) {
                    cancel.cancel();
                    shutdown_flag.store(true, Ordering::SeqCst);
                    break;
                }
                if shutdown_flag.load(Ordering::SeqCst) {
                    break;
                }
                std::thread::sleep(std::time::Duration::from_millis(25));
            })
            .expect("spawn hotkey watcher");
    }

    // 5. Serve. A FATAL transport outcome (worker faulted: an abandoned
    //    native thread may still inject) is a non-zero exit — the caller
    //    must restart the host rather than mistake it for a clean stop.
    let code = match (listen, token_file) {
        (None, None) => {
            eprintln!("[kss-computer-use-host] serving MCP on stdio");
            let outcome = stdio::run(&worker, VERSION, Arc::clone(&shutdown_flag));
            let terminal_hotkey_flag = hotkey_flag.load(Ordering::SeqCst);
            let terminal_shutdown_flag = shutdown_flag.load(Ordering::SeqCst);
            let (status, reason) = hotkey_guard
                .as_ref()
                .map(|guard| guard.status().terminal_codes())
                .unwrap_or(("absent", "none"));
            eprintln!(
                "[kss-computer-use-host] hotkey_terminal status={status} reason={reason} hotkey_flag={terminal_hotkey_flag} shutdown_flag={terminal_shutdown_flag}"
            );
            match outcome {
                stdio::StdioOutcome::Clean => ExitCode::SUCCESS,
                stdio::StdioOutcome::Faulted => {
                    eprintln!(
                        "[kss-computer-use-host] exiting non-zero: worker faulted (shutdown_unknown)"
                    );
                    ExitCode::from(7)
                }
                stdio::StdioOutcome::WorkerInitFailed(m) => {
                    eprintln!("[kss-computer-use-host] worker init failed: {m}");
                    ExitCode::from(4)
                }
            }
        }
        (Some(addr), Some(path)) => {
            let token = match tcp::load_token(&path) {
                Ok(t) => t,
                Err(e) => {
                    eprintln!("[kss-computer-use-host] {e}");
                    worker.shutdown();
                    return ExitCode::from(5);
                }
            };
            match tcp::run(&worker, VERSION, addr, token, Arc::clone(&shutdown_flag)) {
                Ok(()) => ExitCode::SUCCESS,
                Err(e) => {
                    eprintln!("[kss-computer-use-host] tcp transport failed: {e}");
                    ExitCode::from(6)
                }
            }
        }
        (None, Some(_)) | (Some(_), None) => unreachable!("validated in parse"),
    };

    // 6. Cleanup: cancel + runtime shutdown; lock release occurs at OS exit. The
    //    writer lock is held for the WHOLE process lifetime — even after a
    //    fault — so an abandoned native thread can never overlap with a new
    //    host acquiring the desktop.
    cancel.cancel();
    let shutdown = worker.shutdown();
    eprintln!("[kss-computer-use-host] stopped");
    if crate::mcp::worker::shutdown_is_quarantined(shutdown) {
        ExitCode::from(7)
    } else if shutdown_flag.load(Ordering::SeqCst)
        || hotkey_flag.load(Ordering::SeqCst)
        || worker.control_revoked()
    {
        // Structured child-lifecycle status: native cleanup is confirmed, but
        // local hotkey, signal, or desktop-feedback permanently revoked this
        // connection. Broker-requested stdin EOF/close never sets this flag.
        // Preserve this fact even if a failed open made the broker initiate EOF.
        ExitCode::from(8)
    } else {
        code
    }
}

fn install_signal_handlers(flag: &Arc<AtomicBool>) {
    // Minimal signal handling without external crates: register handlers via
    // libc sigaction that only set the atomic flag. On Windows, Ctrl+C/Close
    // events are handled through SetConsoleCtrlHandler.
    #[cfg(unix)]
    {
        unix_signals::install(flag);
    }
    #[cfg(windows)]
    {
        windows_signals::install(flag);
    }
}

#[cfg(unix)]
mod unix_signals {
    use super::*;
    use std::sync::atomic::AtomicBool;

    static mut FLAG_PTR: *const AtomicBool = std::ptr::null();

    extern "C" fn handler(_sig: i32) {
        // SAFETY: async-signal-safe: only an atomic store.
        unsafe {
            if !FLAG_PTR.is_null() {
                (*FLAG_PTR).store(true, Ordering::SeqCst);
            }
        }
    }

    pub fn install(flag: &Arc<AtomicBool>) {
        // Leak the pointer: the flag lives for the whole process.
        let ptr = Arc::into_raw(Arc::clone(flag));
        unsafe {
            FLAG_PTR = ptr;
            for sig in [libc_sigint(), libc_sigterm(), libc_sighup()] {
                libc_signal(sig, handler as *const () as usize);
            }
        }
    }

    extern "C" {
        #[link_name = "signal"]
        fn libc_signal(signum: i32, handler: usize) -> usize;
    }
    fn libc_sigint() -> i32 {
        2
    }
    fn libc_sigterm() -> i32 {
        15
    }
    #[cfg(target_os = "macos")]
    fn libc_sighup() -> i32 {
        1
    }
    #[cfg(not(target_os = "macos"))]
    fn libc_sighup() -> i32 {
        1
    }
}

#[cfg(windows)]
mod windows_signals {
    use super::*;
    use std::sync::atomic::AtomicBool;

    static mut FLAG_PTR: *const AtomicBool = std::ptr::null();

    unsafe extern "system" fn handler(ctrl_type: u32) -> i32 {
        // CTRL_C_EVENT=0, CTRL_BREAK_EVENT=1, CTRL_CLOSE_EVENT=2
        if ctrl_type <= 2 {
            // SAFETY: atomic store only.
            unsafe {
                if !FLAG_PTR.is_null() {
                    (*FLAG_PTR).store(true, Ordering::SeqCst);
                }
            }
            // For close events the OS will kill us after a short grace
            // period; the flag gives the main loop a chance to clean up.
            std::thread::sleep(std::time::Duration::from_millis(500));
            return 1;
        }
        0
    }

    pub fn install(flag: &Arc<AtomicBool>) {
        #[link(name = "kernel32")]
        extern "system" {
            fn SetConsoleCtrlHandler(
                handler: Option<unsafe extern "system" fn(u32) -> i32>,
                add: i32,
            ) -> i32;
        }
        let ptr = Arc::into_raw(Arc::clone(flag));
        unsafe {
            FLAG_PTR = ptr;
            SetConsoleCtrlHandler(Some(handler), 1);
        }
    }
}

fn help_text() -> String {
    format!(
        "kss-computer-use-host {VERSION}\n\
         MCP server exposing computer-control tools (screenshot + input injection).\n\
         \n\
         USAGE:\n\
         \x20   kss-computer-use-host                          Serve MCP over stdio (default)\n\
         \x20   kss-computer-use-host --listen 127.0.0.1:PORT --token-file PATH\n\
         \x20                                             Serve MCP over authenticated loopback TCP\n\
         \x20                                             (interactive Windows test sessions only)\n\
         \x20   kss-computer-use-host --remote-listen IP:PORT --tls-cert server.pem \\\n\
         \x20       --tls-key server.key --token-file host.token [--log-file PATH]\n\
         \x20                                             Serve MCP over TLS + token (direct LAN);\n\
         \x20                                             each authenticated connection spawns this\n\
         \x20                                             same binary in stdio mode as an owned child;\n\
         \x20                                             one control client at a time\n\
         \x20   kss-computer-use-host --describe               Print capabilities and diagnostics (no input)\n\
         \x20   kss-computer-use-host --mock-backend           DIAGNOSTIC mock backend (no real capture,\n\
         \x20                                             no input, no writer lock, no hotkey);\n\
         \x20                                             combinable with stdio or --listen\n\
         \x20   kss-computer-use-host --desktop-feedback PATH  Optional private renderer (default off)\n\
         \x20       [--feedback-accent '#RRGGBB'] [--feedback-label TEXT]\n\
         \x20                                             Passed to each owned remote stdio child;\n\
         \x20                                             explicit enable failure rejects startup;\n\
         \x20                                             loss/Stop revokes this child's control.\n\
         \x20                                             macOS screenshots exclusion unsupported\n\
         \x20                                             until exact renderer-PID capture is wired.\n\
         \x20   kss-computer-use-host --version                Print version\n\
         \x20   kss-computer-use-host --help                   This help\n\
         \n\
         PROTOCOL:\n\
         \x20   Newline-delimited JSON-RPC MCP ({}). stdout is protocol-only;\n\
         \x20   diagnostics go to stderr and never contain tokens or image data.\n\
         \n\
         SAFETY:\n\
         \x20   One host process per desktop (OS-level writer lock).\n\
         \x20   Emergency stop: native hotkey when armed (see --describe),\n\
         \x20   plus Ctrl+C/SIGTERM and client disconnect (EOF).\n",
        crate::mcp::jsonrpc::PROTOCOL_VERSION
    )
}

fn print_describe(mock_backend: bool, feedback: FeedbackConfig) {
    // Pure diagnostics: no screenshots, no input injection.
    let tools = tool_definitions();
    let tool_names: Vec<&str> = tools.iter().map(|t| t.name.as_str()).collect();
    let hotkey_probe = if mock_backend {
        "disabled (mock backend mode)"
    } else {
        "probed at startup (armed state reported on stderr)"
    };
    let describe = serde_json::json!({
        "name": "kss-computer-use-host",
        "version": VERSION,
        "build": super::build_identity(),
        "backend": if mock_backend { "mock" } else { "desktop" },
        "desktop_feedback": feedback.description(),
        "protocol": {
            "mcp_versions": crate::mcp::jsonrpc::SUPPORTED_PROTOCOL_VERSIONS,
            "framing": "newline-delimited JSON-RPC over stdio or loopback TCP",
            "max_frame_bytes": crate::mcp::jsonrpc::MAX_LINE_BYTES,
        },
        "tools": tool_names,
        "transports": {
            "stdio": "default",
            "tcp": "--listen 127.0.0.1:PORT --token-file PATH (loopback only, token first line)"
        },
        "safety": {
            "desktop_writer_lock": if mock_backend {
                "not held (mock backend mode; no real input possible)"
            } else {
                if cfg!(target_os = "linux") {
                    "X11 server-global cooperative selection lease; process-lifetime connection, permanent revocation and per-input verification"
                } else {
                    "OS-level exclusive lock (flock / LockFileEx), held for the whole process lifetime"
                }
            },
            "session_lifetime_seconds": crate::mcp::worker::SESSION_LIFETIME.as_secs(),
            "emergency_hotkey": hotkey_probe,
        },
        "platform": std::env::consts::OS,
    });
    println!(
        "{}",
        serde_json::to_string_pretty(&describe).unwrap_or_default()
    );
}

#[cfg(test)]
mod feedback_cli_tests {
    use super::*;
    fn args(values: &[&str]) -> Vec<String> {
        values.iter().map(|v| (*v).into()).collect()
    }
    #[test]
    fn slow_build_warning_only_for_native_debug_server() {
        for (debug, mock, expected) in [
            (true, false, true),
            (true, true, false),
            (false, false, false),
            (false, true, false),
        ] {
            assert_eq!(slow_build_warning(debug, mock).is_some(), expected);
        }
    }
    #[test]
    fn default_off_and_missing_path_is_not_checked_during_parse() {
        let Mode::Serve { feedback, .. } = Options::parse(&[]).unwrap().mode else {
            panic!("serve")
        };
        assert!(!feedback.enabled());
        let Mode::Serve { feedback, .. } =
            Options::parse(&args(&["--desktop-feedback", "missing-renderer.exe"]))
                .unwrap()
                .mode
        else {
            panic!("serve")
        };
        assert!(feedback.enabled());
    }
    #[test]
    fn style_is_validated_and_describe_never_spawns() {
        assert!(Options::parse(&args(&["--feedback-label", "AI control"])).is_err());
        assert!(Options::parse(&args(&[
            "--desktop-feedback",
            "renderer.exe",
            "--feedback-accent",
            "invalid"
        ]))
        .is_err());
        assert!(matches!(
            Options::parse(&args(&["--describe", "--desktop-feedback", "missing.exe"]))
                .unwrap()
                .mode,
            Mode::Describe { .. }
        ));
    }
    #[test]
    fn remote_supervisor_retains_all_feedback_options_for_owned_child() {
        let options = Options::parse(&args(&[
            "--remote-listen",
            "127.0.0.1:50980",
            "--tls-cert",
            "cert",
            "--tls-key",
            "key",
            "--token-file",
            "token",
            "--desktop-feedback",
            "renderer.exe",
            "--feedback-accent",
            "#ff1122",
            "--feedback-label",
            "AI control",
        ]))
        .unwrap();
        let Mode::ServeRemote(remote) = options.mode else {
            panic!("remote")
        };
        assert_eq!(remote.feedback.executable, Some("renderer.exe".into()));
        assert_eq!(remote.feedback.accent.as_deref(), Some("#ff1122"));
        assert_eq!(remote.feedback.label.as_deref(), Some("AI control"));
    }
}
