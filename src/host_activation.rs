//! Insist host activation: the device asks the console for activation and receives its
//! permanent password as `h1`. Wire format and signed message: docs/ACTIVACION-HOSTS.md.

use base::config::keys;
use hbb_common::{
    anyhow::anyhow,
    bail,
    config::{self, Config},
    log,
    sodiumoxide::crypto::sign,
    tokio, ResultType,
};
use serde::{Deserialize, Serialize};
use std::{
    sync::atomic::{AtomicBool, AtomicI64, Ordering},
    time::Duration,
};

const SIGNED_PREFIX: &str = "insist-host-activation/v1";
const PENDING_INTERVAL: Duration = Duration::from_secs(30);
const SETTLED_INTERVAL: Duration = Duration::from_secs(300);
const ERROR_INTERVAL: Duration = Duration::from_secs(60);
const DISABLED_INTERVAL: Duration = Duration::from_secs(30);
// Report the applied version right away so the console can drop its copy of h1.
const APPLIED_INTERVAL: Duration = Duration::from_secs(1);
const MAX_HOSTNAME: usize = 128;
const MAX_OS: usize = 64;
// Console time minus local time, learned from a rejected timestamp.
static CLOCK_OFFSET: AtomicI64 = AtomicI64::new(0);

/// Host edition: `host-activation = Y` forced by the signed profile, not a stored option.
#[cfg(windows)]
pub fn is_host_edition() -> bool {
    config::OVERWRITE_SETTINGS
        .read()
        .unwrap()
        .get(keys::OPTION_HOST_ACTIVATION)
        .map(String::as_str)
        == Some("Y")
}

pub fn start() {
    static STARTED: AtomicBool = AtomicBool::new(false);
    if STARTED.swap(true, Ordering::SeqCst) {
        return;
    }
    tokio::spawn(async {
        #[cfg(windows)]
        match tokio::task::spawn_blocking(keep_edition_copy).await {
            Ok(Ok(())) => {}
            Ok(Err(err)) => log::warn!("Failed to keep the host edition profile: {err}"),
            Err(err) => log::warn!("Failed to keep the host edition profile: {err}"),
        }
        loop {
            let delay = match poll().await {
                Ok(delay) => delay,
                Err(err) => {
                    hbb_common::throttled_log!(
                        crate::common::API_LOG_INTERVAL,
                        warn,
                        "Host activation failed: {err}"
                    );
                    ERROR_INTERVAL
                }
            };
            tokio::time::sleep(delay).await;
        }
    });
}

/// `--host-activation`: status and code of the running service, one per line.
pub fn print_status() {
    #[cfg(windows)]
    {
        #[link(name = "kernel32")]
        extern "system" {
            fn AttachConsole(process_id: u32) -> i32;
        }
        // The exe is GUI-subsystem: write to the console it was started from. Failure only
        // means there is none (e.g. output redirected to a file), which println! handles.
        unsafe { AttachConsole(u32::MAX) };
    }
    let options = crate::ipc::get_options();
    for key in [
        keys::OPTION_HOST_ACTIVATION_STATUS,
        keys::OPTION_HOST_ACTIVATION_CODE,
    ] {
        println!("{}", options.get(key).map(String::as_str).unwrap_or_default());
    }
}

#[derive(Serialize)]
struct Request {
    v: u32,
    id: String,
    uuid: String,
    pk: String,
    hostname: String,
    os: String,
    ts: i64,
    pw_version: i64,
    sig: String,
}

#[derive(Debug, Deserialize)]
struct Response {
    status: String,
    #[serde(default)]
    code: String,
    #[serde(default)]
    password: Option<Password>,
    #[serde(default)]
    clear_password: bool,
}

#[derive(Debug, Deserialize)]
struct Password {
    version: i64,
    salt: String,
    h1: String,
}

#[derive(Deserialize)]
struct ErrorResponse {
    #[serde(default)]
    error: String,
    #[serde(default)]
    server_time: Option<i64>,
}

/// Keeps `<exe dir>\edition.txt`, a copy of the host profile that the loader falls back to
/// when an update without the profile removes `custom.txt` (insist/EDICIONES.md).
#[cfg(windows)]
fn keep_edition_copy() -> ResultType<()> {
    if !is_host_edition() || !crate::platform::is_installed() {
        return Ok(());
    }
    let exe = std::env::current_exe()?;
    let Some(dir) = exe.parent() else {
        return Ok(());
    };
    let source = dir.join("custom.txt");
    if !source.is_file() {
        return Ok(());
    }
    let data = std::fs::read(&source)?;
    let copy = dir.join(crate::common::EDITION_COPY);
    if std::fs::read(&copy).ok().as_deref() != Some(&data[..]) {
        std::fs::write(&copy, &data)?;
        log::info!("Host edition profile kept in {}", copy.display());
    }
    Ok(())
}

/// Same text the heartbeat reports as `os`, computed once.
fn os_name() -> String {
    static OS: std::sync::OnceLock<String> = std::sync::OnceLock::new();
    OS.get_or_init(|| {
        let system = hbb_common::sysinfo::System::new();
        let os = format!(
            "{} / {}",
            system.distribution_id(),
            system.long_os_version().unwrap_or_default()
        );
        #[cfg(windows)]
        let os = format!("{os} - {}", system.os_version().unwrap_or_default());
        os
    })
    .clone()
}

async fn poll() -> ResultType<Duration> {
    // Exactly "Y": option2bool treats an unset option as on, and this must stay off by default.
    if Config::get_option(keys::OPTION_HOST_ACTIVATION) != "Y"
        || config::option2bool("stop-service", &Config::get_option("stop-service"))
    {
        return Ok(DISABLED_INTERVAL);
    }
    let api = crate::common::get_api_server(
        Config::get_option(keys::OPTION_API_SERVER),
        Config::get_option(keys::OPTION_CUSTOM_RENDEZVOUS_SERVER),
    );
    if api.is_empty() || crate::is_public(&api) {
        return Ok(DISABLED_INTERVAL);
    }
    // h1 is as good as the password: it only travels over HTTPS.
    if !api.starts_with("https://") {
        bail!("API server is not HTTPS");
    }
    let id = Config::get_id();
    if id.is_empty()
        || id.len() > 64
        || !id
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || "_.@-".contains(c))
    {
        bail!("invalid device id");
    }
    let pw_version = applied_version();
    // Not `crate::get_sysinfo()`: the heartbeat calls it at the same time, and a second
    // concurrent call (CPU counters, active user lookup) aborted the SYSTEM server process on a
    // multi-session Windows Server. Only the names are needed here.
    let mut hostname = Config::get_option(keys::OPTION_PRESET_DEVICE_NAME);
    if hostname.is_empty() {
        hostname = crate::common::hostname();
    }
    let os = os_name();
    let os = os.as_str();
    let (sk, pk) = Config::get_key_pair();
    let Some(sk) = sign::SecretKey::from_slice(&sk) else {
        bail!("no device key");
    };
    let mut req = Request {
        v: 1,
        id,
        uuid: crate::encode64(hbb_common::get_uuid()),
        pk: crate::encode64(pk),
        hostname: clean(&hostname, MAX_HOSTNAME),
        os: clean(os, MAX_OS),
        ts: 0,
        pw_version,
        sig: String::new(),
    };
    let url = format!("{api}/api/host-activation");
    let mut retried = false;
    loop {
        let now = hbb_common::get_time() / 1000;
        req.ts = now + CLOCK_OFFSET.load(Ordering::Relaxed);
        let sig = sign::sign_detached(signed_message(&req).as_bytes(), &sk);
        req.sig = crate::encode64(sig.to_bytes());
        let (status, body) =
            crate::post_request_with_status(url.clone(), serde_json::to_string(&req)?, "")
                .await?;
        if !retried {
            if let Some(offset) = clock_offset(status, &body, now) {
                hbb_common::throttled_log!(
                    crate::common::API_LOG_INTERVAL,
                    info,
                    "Host activation: console clock differs by {offset}s"
                );
                CLOCK_OFFSET.store(offset, Ordering::Relaxed);
                retried = true;
                continue;
            }
        }
        let rsp = parse_response(status, &body)?;
        return apply(rsp, pw_version).await;
    }
}

/// A timestamp outside the console's window comes back as 400 with its own Unix time.
fn clock_offset(status: u16, body: &str, now: i64) -> Option<i64> {
    if status != 400 {
        return None;
    }
    let server_time = serde_json::from_str::<ErrorResponse>(body).ok()?.server_time?;
    Some(server_time - now)
}

fn applied_version() -> i64 {
    Config::get_option(keys::OPTION_HOST_ACTIVATION_PW_VERSION)
        .parse()
        .unwrap_or(0)
}

fn signed_message(req: &Request) -> String {
    [
        SIGNED_PREFIX,
        &req.id,
        &req.uuid,
        &req.pk,
        &req.hostname,
        &req.os,
        &req.ts.to_string(),
        &req.pw_version.to_string(),
    ]
    .join("\n")
}

fn clean(s: &str, max_bytes: usize) -> String {
    let mut out = String::new();
    for c in s.chars().filter(|c| !c.is_control()) {
        if out.len() + c.len_utf8() > max_bytes {
            break;
        }
        out.push(c);
    }
    out
}

fn parse_response(status: u16, body: &str) -> ResultType<Response> {
    if status != 200 {
        let error = serde_json::from_str::<ErrorResponse>(body)
            .map(|e| e.error)
            .unwrap_or_default();
        bail!("HTTP {status}: {error}");
    }
    let rsp: Response = serde_json::from_str(body)?;
    if !matches!(
        rsp.status.as_str(),
        "pending" | "approved" | "rejected" | "revoked"
    ) {
        bail!("unknown status {:?}", rsp.status);
    }
    Ok(rsp)
}

fn decode_password(password: &Password) -> ResultType<[u8; 32]> {
    if password.salt.is_empty()
        || password.salt.len() > 128
        || password.salt.chars().any(|c| c.is_control())
    {
        bail!("invalid salt");
    }
    let h1 = crate::decode64(&password.h1)?;
    h1.try_into().map_err(|_| anyhow!("invalid h1 length"))
}

async fn apply(rsp: Response, applied: i64) -> ResultType<Duration> {
    let approved = rsp.status == "approved";
    let pending = rsp.status == "pending";
    Config::set_option(keys::OPTION_HOST_ACTIVATION_STATUS.to_owned(), rsp.status);
    Config::set_option(keys::OPTION_HOST_ACTIVATION_CODE.to_owned(), rsp.code);
    if rsp.clear_password && !approved && applied != 0 {
        crate::trusted_devices::config::update(|| {
            crate::trusted_devices::config::replace_password(|| {
                Config::set_permanent_password_storage_for_sync("", "")
            })
        })
        .await?;
        Config::set_option(keys::OPTION_HOST_ACTIVATION_PW_VERSION.to_owned(), "".to_owned());
        log::info!("Host activation: permanent password cleared");
    }
    if let Some(password) = rsp.password.filter(|p| approved && p.version > applied) {
        let h1 = decode_password(&password)?;
        let salt = password.salt;
        crate::trusted_devices::config::update(move || {
            crate::trusted_devices::config::replace_password(|| {
                Config::set_permanent_password_h1(&h1, &salt)
            })
        })
        .await?;
        Config::set_option(
            keys::OPTION_VERIFICATION_METHOD.to_owned(),
            "use-permanent-password".to_owned(),
        );
        Config::set_option(keys::OPTION_APPROVE_MODE.to_owned(), "password".to_owned());
        Config::set_option(
            keys::OPTION_HOST_ACTIVATION_PW_VERSION.to_owned(),
            password.version.to_string(),
        );
        log::info!("Host activation: permanent password version {} applied", password.version);
        return Ok(APPLIED_INTERVAL);
    }
    Ok(if pending {
        PENDING_INTERVAL
    } else {
        SETTLED_INTERVAL
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn signed_message_matches_spec_vector() {
        let seed: Vec<u8> = (1..=32).collect();
        let seed = sign::Seed::from_slice(&seed).unwrap();
        let (pk, sk) = sign::keypair_from_seed(&seed);
        let req = Request {
            v: 1,
            id: "123456789".to_owned(),
            uuid: "dXVpZC1kZS1wcnVlYmE=".to_owned(),
            pk: crate::encode64(pk.0),
            hostname: clean("PC-PRUEBA\r\n", MAX_HOSTNAME),
            os: "Windows 11".to_owned(),
            ts: 1798000000,
            pw_version: 0,
            sig: String::new(),
        };
        assert_eq!(req.pk, "ebVWLo/mVPlAeLES6KmLp5AfhTrmlb7X4OORC60ElmQ=");
        let sig = sign::sign_detached(signed_message(&req).as_bytes(), &sk);
        assert_eq!(
            crate::encode64(sig.to_bytes()),
            concat!(
                "9CNUEWpP4BFfA25e+nf6y2Ltrp/BL6vhQLUHGWOLATT+r4V6ShsA3lxTRyPxJo69",
                "ZhtazJZh/50fg3U6QOGVDw=="
            )
        );
        assert_eq!(clean(&"ñ".repeat(100), MAX_HOSTNAME).len(), MAX_HOSTNAME);
    }

    #[test]
    fn approved_response_carries_password_hash() {
        let rsp = parse_response(
            200,
            r#"{"status":"approved","code":"ABCD-2345","alias":"Servidor contable",
                "password":{"version":3,"salt":"sal-de-prueba-0123456789abcdefgh",
                "h1":"lJ4PF5yf2qMp+jEhY33lIeRz9IZE0rNv8Ia50gWvsuU="},"clear_password":false}"#,
        )
        .unwrap();
        assert_eq!(rsp.status, "approved");
        assert_eq!(rsp.code, "ABCD-2345");
        let password = rsp.password.unwrap();
        assert_eq!(password.version, 3);
        assert_eq!(
            decode_password(&password).unwrap(),
            config::compute_permanent_password_h1(
                "ClaveDePrueba-123",
                "sal-de-prueba-0123456789abcdefgh"
            )
        );
    }

    #[test]
    fn error_and_unknown_responses_are_rejected() {
        let err = parse_response(400, r#"{"error":"firma inválida"}"#).unwrap_err();
        assert!(err.to_string().contains("firma inválida"));
        assert!(parse_response(200, r#"{"status":"approved?","code":"X"}"#).is_err());
        let revoked = r#"{"status":"revoked","code":"ABCD-2345","clear_password":true}"#;
        let rsp = parse_response(200, revoked).unwrap();
        assert!(rsp.clear_password && rsp.password.is_none());
    }

    #[test]
    fn rejected_timestamp_yields_console_clock_offset() {
        let skewed = r#"{"error":"hora fuera de margen","server_time":1798000300}"#;
        assert_eq!(clock_offset(400, skewed, 1798000000), Some(300));
        assert_eq!(clock_offset(400, skewed, 1798000500), Some(-200));
        assert_eq!(clock_offset(400, r#"{"error":"firma inválida"}"#, 1798000000), None);
        assert_eq!(clock_offset(200, skewed, 1798000000), None);
        assert!(parse_response(400, skewed)
            .unwrap_err()
            .to_string()
            .contains("hora fuera de margen"));
    }
}
