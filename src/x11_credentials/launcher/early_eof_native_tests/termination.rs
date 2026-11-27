//! Parent-only SIGCHLD receipt, never a competing waitid consumer.
use std::sync::atomic::{AtomicI32, Ordering};
static PID: AtomicI32 = AtomicI32::new(0);
static CODE: AtomicI32 = AtomicI32::new(0);
static STATUS: AtomicI32 = AtomicI32::new(0);
extern "C" fn receipt(_: i32, info: *mut libc::siginfo_t, _: *mut libc::c_void) {
    if info.is_null() {
        return;
    }
    let info = unsafe { &*info };
    if info.si_code != libc::CLD_EXITED
        && info.si_code != libc::CLD_KILLED
        && info.si_code != libc::CLD_DUMPED
    {
        return;
    }
    CODE.store(info.si_code, Ordering::Relaxed);
    STATUS.store(unsafe { info.si_status() }, Ordering::Relaxed);
    PID.store(unsafe { info.si_pid() }, Ordering::Release);
}
pub(super) struct Receipt(libc::sigaction);
impl Receipt {
    pub fn install() -> Self {
        PID.store(0, Ordering::Release);
        CODE.store(0, Ordering::Relaxed);
        STATUS.store(0, Ordering::Relaxed);
        let mut action: libc::sigaction = unsafe { std::mem::zeroed() };
        let mut old: libc::sigaction = unsafe { std::mem::zeroed() };
        action.sa_sigaction = receipt as *const () as usize;
        action.sa_flags = libc::SA_SIGINFO | libc::SA_NOCLDSTOP;
        assert_eq!(unsafe { libc::sigemptyset(&mut action.sa_mask) }, 0);
        assert_eq!(
            unsafe { libc::sigaction(libc::SIGCHLD, &action, &mut old) },
            0,
            "C1_FIXTURE_INFRA: install isolated parent termination receipt"
        );
        Self(old)
    }
    pub fn for_pid(&self, pid: i32) -> Option<(i32, i32)> {
        (PID.load(Ordering::Acquire) == pid)
            .then(|| (CODE.load(Ordering::Relaxed), STATUS.load(Ordering::Relaxed)))
    }
}
impl Drop for Receipt {
    fn drop(&mut self) {
        unsafe {
            libc::sigaction(libc::SIGCHLD, &self.0, std::ptr::null_mut());
        }
    }
}
