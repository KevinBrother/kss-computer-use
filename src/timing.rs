//! Opt-in local timings. Neither the producer nor the writer accepts payloads.
use std::fs::OpenOptions;
use std::io::Write;
use std::path::PathBuf;
use std::sync::mpsc::{sync_channel, SyncSender};
use std::sync::OnceLock;
use std::time::Instant;

#[derive(Clone, Copy)]
pub(crate) enum Stage {
    Capture,
    Scale,
    Decode,
    Inject,
    Settle,
    StdioQueue,
    ToolEncode,
    StdioEmit,
}

impl Stage {
    fn label(self) -> &'static str {
        match self {
            Self::Capture => "capture",
            Self::Scale => "scale",
            Self::Decode => "decode",
            Self::Inject => "inject",
            Self::Settle => "settle",
            Self::StdioQueue => "stdio_queue",
            Self::ToolEncode => "tool_encode",
            Self::StdioEmit => "stdio_emit",
        }
    }
}

struct Sample {
    stage: Stage,
    us: u128,
    bytes: Option<usize>,
}

fn sender() -> Option<&'static SyncSender<Sample>> {
    static SINK: OnceLock<Option<SyncSender<Sample>>> = OnceLock::new();
    SINK.get_or_init(|| {
        if std::env::var_os("KSS_COMPUTER_USE_TIMING").as_deref() != Some("1".as_ref()) {
            return None;
        }
        let path = PathBuf::from(std::env::var_os("KSS_COMPUTER_USE_TIMING_FILE")?);
        if !path.is_absolute() {
            return None;
        }
        #[cfg(windows)]
        if !matches!(path.components().next(), Some(std::path::Component::Prefix(prefix))
            if matches!(prefix.kind(), std::path::Prefix::Disk(_) | std::path::Prefix::VerbatimDisk(_))) {
            return None; // No device namespaces, named pipes or UNC paths.
        }
        // No disk I/O on producers. A slow sink can drop samples, never stall control.
        let (tx, rx) = sync_channel::<Sample>(256);
        std::thread::Builder::new()
            .name("computer-timing".into())
            .spawn(move || {
                // Atomically require a new file: never follow a final symlink, open a FIFO,
                // or append to another stream (including the host's stderr or stdout).
                let mut options = OpenOptions::new();
                options.write(true).create_new(true);
                #[cfg(unix)]
                {
                    use std::os::unix::fs::OpenOptionsExt;
                    options.mode(0o600);
                }
                let Ok(mut file) = options.open(path) else { return };
                if !file.metadata().is_ok_and(|m| m.is_file()) {
                    return;
                }
                for sample in rx {
                    let stage = sample.stage.label();
                    let us = sample.us;
                    let line = match sample.bytes {
                        Some(n) => format!("[kss-timing] stage={stage} duration_us={us} bytes={n}\n"),
                        None => format!("[kss-timing] stage={stage} duration_us={us}\n"),
                    };
                    if file.write_all(line.as_bytes()).is_err() {
                        break;
                    }
                }
            })
            .ok()?;
        Some(tx)
    })
    .as_ref()
}

pub(crate) struct Timer(Option<(&'static SyncSender<Sample>, Instant, Stage)>);

impl Timer {
    pub(crate) fn start(stage: Stage) -> Self {
        Self(sender().map(|tx| (tx, Instant::now(), stage)))
    }

    pub(crate) fn finish(self, bytes: Option<usize>) {
        if let Some((tx, start, stage)) = self.0 {
            let _ = tx.try_send(Sample {
                stage,
                us: start.elapsed().as_micros(),
                bytes,
            });
        }
    }
}
