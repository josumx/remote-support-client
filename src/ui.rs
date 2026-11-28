use std::{
    collections::HashMap,
    iter::FromIterator,
    sync::{Arc, Mutex},
};

use sciter::Value;

use hbb_common::{
    allow_err,
    config::{LocalConfig, PeerConfig},
    log,
};

#[cfg(not(feature = "flutter"))]
use crate::ui_session_interface::Session;
use crate::{common::get_app_name, ipc, ui_interface::*};

mod cm;
#[cfg(feature = "inline")]
pub mod inline;
pub mod remote;

#[allow(dead_code)]
type Status = (i32, bool, i64, String);

lazy_static::lazy_static! {
    // stupid workaround for https://sciter.com/forums/topic/crash-on-latest-tis-mac-sdk-sometimes/
    static ref STUPID_VALUES: Mutex<Vec<Arc<Vec<Value>>>> = Default::default();
}

#[cfg(not(feature = "flutter"))]
lazy_static::lazy_static! {
    pub static ref CUR_SESSION: Arc<Mutex<Option<Session<remote::SciterHandler>>>> = Default::default();
}

struct UIHostHandler;

pub fn start(args: &mut [String]) {
    #[cfg(target_os = "macos")]
    crate::platform::delegate::show_dock();
    #[cfg(all(target_os = "linux", feature = "inline"))]
    {
        let app_dir = std::env::var("APPDIR").unwrap_or("".to_string());
        let mut so_path = "/usr/share/rustdesk/libsciter-gtk.so".to_owned();
        for (prefix, dir) in [
            ("", "/usr"),
            ("", "/app"),
            (&app_dir, "/usr"),
            (&app_dir, "/app"),
        ]
        .iter()
        {
            let path = format!("{prefix}{dir}/share/rustdesk/libsciter-gtk.so");
            if std::path::Path::new(&path).exists() {
                so_path = path;
                break;
            }
        }
        sciter::set_library(&so_path).ok();
    }
    #[cfg(windows)]
    // Check if there is a sciter.dll nearby.
    if let Ok(exe) = std::env::current_exe() {
        if let Some(parent) = exe.parent() {
            let sciter_dll_path = parent.join("sciter.dll");
            if sciter_dll_path.exists() {
                // Try to set the sciter dll.
                let p = sciter_dll_path.to_string_lossy().to_string();
                log::debug!("Found dll:{}, \n {:?}", p, sciter::set_library(&p));
            }
        }
    }
    // https://github.com/c-smile/sciter-sdk/blob/master/include/sciter-x-types.h
    // https://github.com/rustdesk/rustdesk/issues/132#issuecomment-886069737
    #[cfg(windows)]
    allow_err!(sciter::set_options(sciter::RuntimeOptions::GfxLayer(
        sciter::GFX_LAYER::WARP
    )));
    use sciter::SCRIPT_RUNTIME_FEATURES::*;
    allow_err!(sciter::set_options(sciter::RuntimeOptions::ScriptFeatures(
        ALLOW_FILE_IO as u8 | ALLOW_SOCKET_IO as u8 | ALLOW_EVAL as u8 | ALLOW_SYSINFO as u8
    )));
    let mut frame = sciter::WindowBuilder::main_window().create();
    #[cfg(windows)]
    allow_err!(sciter::set_options(sciter::RuntimeOptions::UxTheming(true)));
    frame.set_title(&crate::get_app_name());
    #[cfg(target_os = "macos")]
    crate::platform::delegate::make_menubar(frame.get_host(), args.is_empty());
    #[cfg(windows)]
    crate::platform::try_set_window_foreground(frame.get_hwnd() as _);
    let page;
    if args.len() > 1 && args[0] == "--play" {
        args[0] = "--connect".to_owned();
        let path: std::path::PathBuf = (&args[1]).into();
        let id = path
            .file_stem()
            .map(|p| p.to_str().unwrap_or(""))
            .unwrap_or("")
            .to_owned();
        args[1] = id;
    }
    if args.is_empty() {
        std::thread::spawn(move || check_zombie());
        crate::common::check_software_update();
        frame.event_handler(UI {});
        frame.sciter_handler(UIHostHandler {});
        page = "index.html";
        // Start pulse audio local server.
        #[cfg(target_os = "linux")]
        std::thread::spawn(crate::ipc::start_pa);
    } else if args[0] == "--install" {
        frame.event_handler(UI {});
        frame.sciter_handler(UIHostHandler {});
        page = "install.html";
    } else if args[0] == "--cm" {
        frame.register_behavior("connection-manager", move || {
            Box::new(cm::SciterConnectionManager::new())
        });
        page = "cm.html";
        *cm::HIDE_CM.lock().unwrap() = crate::ipc::get_config("hide_cm")
            .ok()
            .flatten()
            .unwrap_or_default()
            == "true";
    } else if (args[0] == "--connect"
        || args[0] == "--file-transfer"
        || args[0] == "--port-forward"
        || args[0] == "--rdp")
        && args.len() > 1
    {
        #[cfg(windows)]
        {
            let hw = frame.get_host().get_hwnd();
            crate::platform::windows::enable_lowlevel_keyboard(hw as _);
        }
        let mut iter = args.iter();
        let Some(cmd) = iter.next() else {
            log::error!("Failed to get cmd arg");
            return;
        };
        let cmd = cmd.to_owned();
        let Some(id) = iter.next() else {
            log::error!("Failed to get id arg");
            return;
        };
        let id = id.to_owned();
        let pass = iter.next().unwrap_or(&"".to_owned()).clone();
        let args: Vec<String> = iter.map(|x| x.clone()).collect();
        frame.set_title(&id);
        frame.register_behavior("native-remote", move || {
            let handler =
                remote::SciterSession::new(cmd.clone(), id.clone(), pass.clone(), args.clone());
            #[cfg(not(feature = "flutter"))]
            {
                *CUR_SESSION.lock().unwrap() = Some(handler.inner());
            }
            Box::new(handler)
        });
        page = "remote.html";
    } else {
        log::error!("Wrong command: {:?}", args);
        return;
    }
    #[cfg(feature = "inline")]
    {
        let html = if page == "index.html" {
            inline::get_index()
        } else if page == "cm.html" {
            inline::get_cm()
        } else if page == "install.html" {
            inline::get_install()
        } else {
            inline::get_remote()
        };
        frame.load_html(html.as_bytes(), Some(page));
    }
    #[cfg(not(feature = "inline"))]
    frame.load_file(&format!(
        "file://{}/src/ui/{}",
        std::env::current_dir()
            .map(|c| c.display().to_string())
            .unwrap_or("".to_owned()),
        page
    ));
    let hide_cm = *cm::HIDE_CM.lock().unwrap();
    if !args.is_empty() && args[0] == "--cm" && hide_cm {
        // run_app calls expand(show) + run_loop, we use collapse(hide) + run_loop instead to create a hidden window
        frame.collapse(true);
        frame.run_loop();
        return;
    }
    frame.run_app();
}

struct UI {}

impl UI {
    fn recent_sessions_updated(&self) -> bool {
        recent_sessions_updated()
    }

    fn get_id(&self) -> String {
        ipc::get_id()
    }

    fn temporary_password(&mut self) -> String {
        temporary_password()
    }

    fn update_temporary_password(&self) {
        update_temporary_password()
    }

    fn set_permanent_password(&self, password: String) {
        let _ = set_permanent_password_with_result(password);
    }

    fn is_local_permanent_password_set(&self) -> bool {
        is_local_permanent_password_set()
    }

    fn is_permanent_password_set(&self) -> bool {
        is_permanent_password_set()
    }

    fn get_remote_id(&mut self) -> String {
        LocalConfig::get_remote_id()
    }

    fn set_remote_id(&mut self, id: String) {
        LocalConfig::set_remote_id(&id);
    }

    fn goto_install(&mut self) {
        goto_install();
    }

    fn install_me(&mut self, _options: String, _path: String) {
        install_me(_options, _path, false, false);
    }

    fn update_me(&self, _path: String) {
        update_me(_path);
    }

    fn run_without_install(&self) {
        run_without_install();
    }

    fn show_run_without_install(&self) -> bool {
        show_run_without_install()
    }

    fn get_license(&self) -> String {
        get_license()
    }

    fn get_option(&self, key: String) -> String {
        get_option(key)
    }

    fn get_local_option(&self, key: String) -> String {
        get_local_option(key)
    }

    fn set_local_option(&self, key: String, value: String) {
        set_local_option(key, value);
    }

    fn peer_has_password(&self, id: String) -> bool {
        peer_has_password(id)
    }

    fn forget_password(&self, id: String) {
        forget_password(id)
    }

    fn get_peer_option(&self, id: String, name: String) -> String {
        get_peer_option(id, name)
    }

    fn set_peer_option(&self, id: String, name: String, value: String) {
        set_peer_option(id, name, value)
    }

    fn using_public_server(&self) -> bool {
        crate::using_public_server()
    }

    fn is_incoming_only(&self) -> bool {
        hbb_common::config::is_incoming_only()
    }

    pub fn is_outgoing_only(&self) -> bool {
        hbb_common::config::is_outgoing_only()
    }

    pub fn is_custom_client(&self) -> bool {
        crate::common::is_custom_client()
    }

    pub fn is_disable_settings(&self) -> bool {
        hbb_common::config::is_disable_settings()
    }

    pub fn is_disable_account(&self) -> bool {
        hbb_common::config::is_disable_account()
    }

    pub fn is_disable_installation(&self) -> bool {
        hbb_common::config::is_disable_installation()
    }

    pub fn is_disable_ab(&self) -> bool {
        hbb_common::config::is_disable_ab()
    }

    fn get_options(&self) -> Value {
        let hashmap: HashMap<String, String> =
            serde_json::from_str(&get_options()).unwrap_or_default();
        let mut m = Value::map();
        for (k, v) in hashmap {
            m.set_item(k, v);
        }
        m
    }

    fn test_if_valid_server(&self, host: String, test_with_proxy: bool) -> String {
        test_if_valid_server(host, test_with_proxy)
    }

    fn get_sound_inputs(&self) -> Value {
        Value::from_iter(get_sound_inputs())
    }

    fn set_options(&self, v: Value) {
        let mut m = HashMap::new();
        for (k, v) in v.items() {
            if let Some(k) = k.as_string() {
                if let Some(v) = v.as_string() {
                    if !v.is_empty() {
                        m.insert(k, v);
                    }
                }
            }
        }
        set_options(m);
    }

    fn set_option(&self, key: String, value: String) {
        set_option(key, value);
    }

    fn install_path(&mut self) -> String {
        install_path()
    }

    fn install_options(&self) -> String {
        install_options()
    }

    fn get_socks(&self) -> Value {
        Value::from_iter(get_socks())
    }

    fn set_socks(&self, proxy: String, username: String, password: String) {
        set_socks(proxy, username, password)
    }

    fn is_installed(&self) -> bool {
        is_installed()
    }

    fn get_supported_privacy_mode_impls(&self) -> String {
        serde_json::to_string(&crate::privacy_mode::get_supported_privacy_mode_impl())
            .unwrap_or_default()
    }

    fn is_root(&self) -> bool {
        is_root()
    }

    fn is_release(&self) -> bool {
        #[cfg(not(debug_assertions))]
        return true;
        #[cfg(debug_assertions)]
        return false;
    }

    fn is_share_rdp(&self) -> bool {
        is_share_rdp()
    }

    fn set_share_rdp(&self, _enable: bool) {
        set_share_rdp(_enable);
    }

    fn is_installed_lower_version(&self) -> bool {
        is_installed_lower_version()
    }

    fn closing(&mut self, x: i32, y: i32, w: i32, h: i32) {
        crate::server::input_service::fix_key_down_timeout_at_exit();
        LocalConfig::set_size(x, y, w, h);
    }

    fn get_size(&mut self) -> Value {
        let s = LocalConfig::get_size();
        let mut v = Vec::new();
        v.push(s.0);
        v.push(s.1);
        v.push(s.2);
        v.push(s.3);
        Value::from_iter(v)
    }

    fn get_mouse_time(&self) -> f64 {
        get_mouse_time()
    }

    fn check_mouse_time(&self) {
        check_mouse_time()
    }

    fn get_connect_status(&mut self) -> Value {
        let mut v = Value::array(0);
        let x = get_connect_status();
        v.push(x.status_num);
        v.push(x.key_confirmed);
        v.push(x.id);
        v
    }

    #[inline]
    fn get_peer_value(id: String, p: PeerConfig) -> Value {
        let values = vec![
            id,
            p.info.username.clone(),
            p.info.hostname.clone(),
            p.info.platform.clone(),
            p.options.get("alias").unwrap_or(&"".to_owned()).to_owned(),
        ];
        Value::from_iter(values)
    }

    fn get_peer(&self, id: String) -> Value {
        let c = get_peer(id.clone());
        Self::get_peer_value(id, c)
    }

    fn get_fav(&self) -> Value {
        Value::from_iter(get_fav())
    }

    fn store_fav(&self, fav: Value) {
        let mut tmp = vec![];
        fav.values().for_each(|v| {
            if let Some(v) = v.as_string() {
                if !v.is_empty() {
                    tmp.push(v);
                }
            }
        });
        store_fav(tmp);
    }

    fn get_recent_sessions(&mut self) -> Value {
        // to-do: limit number of recent sessions, and remove old peer file
        let peers: Vec<Value> = PeerConfig::peers(None)
            .drain(..)
            .map(|p| Self::get_peer_value(p.0, p.2))
            .collect();
        Value::from_iter(peers)
    }

    fn get_icon(&mut self) -> String {
        get_icon()
    }

    fn remove_peer(&mut self, id: String) {
        PeerConfig::remove(&id);
    }

    fn remove_discovered(&mut self, id: String) {
        remove_discovered(id);
    }

    fn send_wol(&mut self, id: String) {
        crate::lan::send_wol(id)
    }

    fn new_remote(&mut self, id: String, remote_type: String, force_relay: bool) {
        new_remote(id, remote_type, force_relay)
    }

    fn is_process_trusted(&mut self, _prompt: bool) -> bool {
        is_process_trusted(_prompt)
    }

    fn is_can_screen_recording(&mut self, _prompt: bool) -> bool {
        is_can_screen_recording(_prompt)
    }

    fn is_installed_daemon(&mut self, _prompt: bool) -> bool {
        is_installed_daemon(_prompt)
    }

    fn get_error(&mut self) -> String {
        get_error()
    }

    fn is_login_wayland(&mut self) -> bool {
        is_login_wayland()
    }

    fn current_is_wayland(&mut self) -> bool {
        current_is_wayland()
    }

    fn get_software_update_url(&self) -> String {
        crate::SOFTWARE_UPDATE_URL.lock().unwrap().clone()
    }

    fn get_new_version(&self) -> String {
        get_new_version()
    }

    fn get_version(&self) -> String {
        get_version()
    }

    fn get_fingerprint(&self) -> String {
        get_fingerprint()
    }

    fn get_app_name(&self) -> String {
        get_app_name()
    }

    fn get_software_ext(&self) -> String {
        #[cfg(windows)]
        let p = "exe";
        #[cfg(target_os = "macos")]
        let p = "dmg";
        #[cfg(target_os = "linux")]
        let p = "deb";
        p.to_owned()
    }

    fn get_software_store_path(&self) -> String {
        let mut p = std::env::temp_dir();
        let name = crate::SOFTWARE_UPDATE_URL
            .lock()
            .unwrap()
            .split("/")
            .last()
            .map(|x| x.to_owned())
            .unwrap_or(crate::get_app_name());
        p.push(name);
        format!("{}.{}", p.to_string_lossy(), self.get_software_ext())
    }

    fn create_shortcut(&self, _id: String) {
        #[cfg(windows)]
        create_shortcut(_id)
    }

    fn discover(&self) {
        std::thread::spawn(move || {
            allow_err!(crate::lan::discover());
        });
    }

    fn get_lan_peers(&self) -> String {
        // let peers = get_lan_peers()
        //     .into_iter()
        //     .map(|mut peer| {
        //         (
        //             peer.remove("id").unwrap_or_default(),
        //             peer.remove("username").unwrap_or_default(),
        //             peer.remove("hostname").unwrap_or_default(),
        //             peer.remove("platform").unwrap_or_default(),
        //         )
        //     })
        //     .collect::<Vec<(String, String, String, String)>>();
        serde_json::to_string(&get_lan_peers()).unwrap_or_default()
    }

    fn get_uuid(&self) -> String {
        get_uuid()
    }

    fn open_url(&self, url: String) {
        #[cfg(windows)]
        let p = "explorer";
        #[cfg(target_os = "macos")]
        let p = "open";
        #[cfg(target_os = "linux")]
        let p = if std::path::Path::new("/usr/bin/firefox").exists() {
            "firefox"
        } else {
            "xdg-open"
        };
        allow_err!(std::process::Command::new(p).arg(url).spawn());
    }

    fn change_id(&self, id: String) {
        reset_async_job_status();
        let old_id = self.get_id();
        change_id_shared(id, old_id);
    }

    fn http_request(&self, url: String, method: String, body: Option<String>, header: String) {
        http_request(url, method, body, header)
    }

    fn post_request(&self, url: String, body: String, header: String) {
        post_request(url, body, header)
    }

    fn is_ok_change_id(&self) -> bool {
        hbb_common::machine_uid::get().is_ok()
    }

    fn get_async_job_status(&self) -> String {
        get_async_job_status()
    }

    fn get_http_status(&self, url: String) -> Option<String> {
        get_async_http_status(url)
    }

    fn t(&self, name: String) -> String {
        crate::client::translate(name)
    }

    fn is_xfce(&self) -> bool {
        crate::platform::is_xfce()
    }

    fn get_api_server(&self) -> String {
        get_api_server()
    }

    fn has_hwcodec(&self) -> bool {
        has_hwcodec()
    }

    fn has_vram(&self) -> bool {
        has_vram()
    }

    fn get_langs(&self) -> String {
        get_langs()
    }

    fn video_save_directory(&self, root: bool) -> String {
        video_save_directory(root)
    }

    fn handle_relay_id(&self, id: String) -> String {
        handle_relay_id(&id).to_owned()
    }

    fn get_login_device_info(&self) -> String {
        get_login_device_info_json()
    }

    fn support_remove_wallpaper(&self) -> bool {
        support_remove_wallpaper()
    }

    fn has_valid_2fa(&self) -> bool {
        has_valid_2fa()
    }

    fn generate2fa(&self) -> String {
        generate2fa()
    }

    pub fn verify2fa(&self, code: String) -> bool {
        verify2fa(code)
    }

    fn verify_login(&self, raw: String, id: String) -> bool {
        crate::verify_login(&raw, &id)
    }

    fn generate_2fa_img_src(&self, data: String) -> String {
        let v = qrcode_generator::to_png_to_vec(data, qrcode_generator::QrCodeEcc::Low, 128)
            .unwrap_or_default();
        let s = hbb_common::sodiumoxide::base64::encode(
            v,
            hbb_common::sodiumoxide::base64::Variant::Original,
        );
        format!("data:image/png;base64,{s}")
    }

    pub fn check_hwcodec(&self) {
        check_hwcodec()
    }

    fn is_option_fixed(&self, key: String) -> bool {
        crate::ui_interface::is_option_fixed(&key)
    }

    fn get_builtin_option(&self, key: String) -> String {
        crate::ui_interface::get_builtin_option(&key)
    }

    fn is_remote_modify_enabled_by_control_permissions(&self) -> String {
        match crate::ui_interface::is_remote_modify_enabled_by_control_permissions() {
            Some(true) => "true",
            Some(false) => "false",
            None => "",
        }
        .to_string()
    }
}

impl sciter::EventHandler for UI {
    sciter::dispatch_script_call! {
        fn t(String);
        fn get_api_server();
        fn is_xfce();
        fn using_public_server();
        fn is_custom_client();
        fn is_outgoing_only();
        fn is_incoming_only();
        fn is_disable_settings();
        fn is_disable_account();
        fn is_disable_installation();
        fn is_disable_ab();
        fn get_id();
        fn temporary_password();
        fn update_temporary_password();
        fn set_permanent_password(String);
        fn is_local_permanent_password_set();
        fn is_permanent_password_set();
        fn get_remote_id();
        fn set_remote_id(String);
        fn closing(i32, i32, i32, i32);
        fn get_size();
        fn new_remote(String, String, bool);
        fn send_wol(String);
        fn remove_peer(String);
        fn remove_discovered(String);
        fn get_connect_status();
        fn get_mouse_time();
        fn check_mouse_time();
        fn get_recent_sessions();
        fn get_peer(String);
        fn get_fav();
        fn store_fav(Value);
        fn recent_sessions_updated();
        fn get_icon();
        fn install_me(String, String);
        fn is_installed();
        fn get_supported_privacy_mode_impls();
        fn is_root();
        fn is_release();
        fn set_socks(String, String, String);
        fn get_socks();
        fn is_share_rdp();
        fn set_share_rdp(bool);
        fn is_installed_lower_version();
        fn install_path();
        fn install_options();
        fn goto_install();
        fn is_process_trusted(bool);
        fn is_can_screen_recording(bool);
        fn is_installed_daemon(bool);
        fn get_error();
        fn is_login_wayland();
        fn current_is_wayland();
        fn get_options();
        fn get_option(String);
        fn get_local_option(String);
        fn set_local_option(String, String);
        fn get_peer_option(String, String);
        fn peer_has_password(String);
        fn forget_password(String);
        fn set_peer_option(String, String, String);
        fn get_license();
        fn test_if_valid_server(String, bool);
        fn get_sound_inputs();
        fn set_options(Value);
        fn set_option(String, String);
        fn get_software_update_url();
        fn get_new_version();
        fn get_version();
        fn get_fingerprint();
        fn update_me(String);
        fn show_run_without_install();
        fn run_without_install();
        fn get_app_name();
        fn get_software_store_path();
        fn get_software_ext();
        fn open_url(String);
        fn change_id(String);
        fn get_async_job_status();
        fn post_request(String, String, String);
        fn is_ok_change_id();
        fn create_shortcut(String);
        fn discover();
        fn get_lan_peers();
        fn get_uuid();
        fn has_hwcodec();
        fn has_vram();
        fn get_langs();
        fn video_save_directory(bool);
        fn handle_relay_id(String);
        fn get_login_device_info();
        fn support_remove_wallpaper();
        fn has_valid_2fa();
        fn generate2fa();
        fn generate_2fa_img_src(String);
        fn verify2fa(String);
        fn check_hwcodec();
        fn verify_login(String, String);
        fn is_option_fixed(String);
        fn get_builtin_option(String);
        fn is_remote_modify_enabled_by_control_permissions();
    }
}

impl sciter::host::HostHandler for UIHostHandler {
    fn on_graphics_critical_failure(&mut self) {
        log::error!("Critical rendering error: e.g. DirectX gfx driver error. Most probably bad gfx drivers.");
    }
}

#[cfg(not(target_os = "linux"))]
fn get_sound_inputs() -> Vec<String> {
    let mut out = Vec::new();
    use cpal::traits::{DeviceTrait, HostTrait};
    let host = cpal::default_host();
    if let Ok(devices) = host.devices() {
        for device in devices {
            if device.default_input_config().is_err() {
                continue;
            }
            if let Ok(name) = device.name() {
                out.push(name);
            }
        }
    }
    out
}

#[cfg(target_os = "linux")]
fn get_sound_inputs() -> Vec<String> {
    crate::platform::linux::get_pa_sources()
        .drain(..)
        .map(|x| x.1)
        .collect()
}

// sacrifice some memory
pub fn value_crash_workaround(values: &[Value]) -> Arc<Vec<Value>> {
    let persist = Arc::new(values.to_vec());
    STUPID_VALUES.lock().unwrap().push(persist.clone());
    persist
}

pub fn get_icon() -> String {
    // 128x128
    #[cfg(target_os = "macos")]
    // 128x128 on 160x160 canvas, then shrink to 128, mac looks better with padding
    {
        "data:image/png;base64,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".into()
    }
    #[cfg(not(target_os = "macos"))] // 128x128 no padding
    {
        "data:image/png;base64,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".into()
    }
}
