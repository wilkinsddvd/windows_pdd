#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde_json::{json, Value};
use std::{
    io::{BufRead, BufReader, Write},
    process::{Child, ChildStdin, Command, Stdio},
    sync::Mutex,
};
use tauri::{path::BaseDirectory, AppHandle, Emitter, Manager, State};

#[derive(Default)]
struct Collector(Mutex<Option<(Child, ChildStdin)>>);

fn spawn(app: &AppHandle) -> Result<Child, String> {
    #[cfg(windows)]
    let mut command = {
        use std::os::windows::process::CommandExt;
        let exe = app.path().resolve("pdd-collector.exe", BaseDirectory::Resource)
            .map_err(|e| e.to_string())?;
        let mut command = Command::new(exe);
        command.creation_flags(0x08000000);
        command
    };
    #[cfg(not(windows))]
    let mut command = {
        let script = app.path().resolve("collector/pdd_collector.py", BaseDirectory::Resource)
            .map_err(|e| e.to_string())?;
        let mut command = Command::new("python3");
        command.arg(script);
        command
    };
    command.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null())
        .spawn().map_err(|e| format!("启动采集器失败：{e}"))
}

fn send(app: AppHandle, state: State<Collector>, value: Value) -> Result<(), String> {
    let mut slot = state.0.lock().map_err(|e| e.to_string())?;
    if let Some((child, _)) = slot.as_mut() {
        if child.try_wait().map_err(|e| e.to_string())?.is_some() {
            *slot = None;
        }
    }
    if slot.is_none() {
        let mut child = spawn(&app)?;
        let stdin = child.stdin.take().ok_or("采集器输入不可用")?;
        let stdout = child.stdout.take().ok_or("采集器输出不可用")?;
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                if let Ok(value) = serde_json::from_str::<Value>(&line) {
                    let _ = app.emit("collector-event", value);
                }
            }
            let _ = app.emit("collector-event", json!({"event": "exited", "message": "采集器已退出"}));
        });
        *slot = Some((child, stdin));
    }
    let (_, stdin) = slot.as_mut().ok_or("采集器未启动")?;
    writeln!(stdin, "{value}").map_err(|e| e.to_string())
}

#[tauri::command]
fn start_login(app: AppHandle, state: State<Collector>) -> Result<(), String> {
    send(app, state, json!({"action": "start_login"}))
}

#[tauri::command]
fn start_collector(
    app: AppHandle, state: State<Collector>, keyword: String, pages: u32,
    delay: f64, max_items: u32, product_url: Option<String>, current_page: bool, current_list: bool,
) -> Result<(), String> {
    send(app, state, json!({"action": "collect", "keyword": keyword, "pages": pages,
        "delay": delay, "max_items": max_items, "product_url": product_url,
        "current_page": current_page, "current_list": current_list}))
}

#[tauri::command]
fn resume_collector(app: AppHandle, state: State<Collector>) -> Result<(), String> {
    send(app, state, json!({"action": "resume"}))
}

#[tauri::command]
fn collector_checkpoint(app: AppHandle, state: State<Collector>) -> Result<(), String> {
    send(app, state, json!({"action": "checkpoint"}))
}

#[tauri::command]
fn sync_cloud(app: AppHandle, state: State<Collector>, operation: String,
    base: String, token: String, items: Vec<Value>, pool: Vec<Value>, settings: Value, batch_id: Option<String>,
) -> Result<(), String> {
    send(app, state, json!({"action": "cloud", "operation": operation,
        "base": base, "token": token, "items": items, "pool": pool, "settings": settings, "batch_id": batch_id}))
}

#[tauri::command]
fn import_ozon(app: AppHandle, state: State<Collector>, client_id: String, api_key: String,
    items: Vec<Value>, store_id: String,
) -> Result<(), String> {
    send(app, state, json!({"action":"ozon_import", "client_id": client_id, "api_key": api_key,
        "items": items, "store_id": store_id}))
}

#[tauri::command]
fn ozon_import_status(app: AppHandle, state: State<Collector>, client_id: String, api_key: String,
    task_id: String, store_id: String,
) -> Result<(), String> {
    send(app, state, json!({"action":"ozon_status", "client_id":client_id, "api_key":api_key,
        "task_id":task_id, "store_id":store_id}))
}

#[tauri::command]
fn ozon_command(app: AppHandle, state: State<Collector>, action: String, store_id: String,
    client_id: String, api_key: String, data: Value,
) -> Result<(), String> {
    let mut command = json!({"action": action, "store_id": store_id,
        "client_id": client_id, "api_key": api_key});
    if let (Some(target), Some(extra)) = (command.as_object_mut(), data.as_object()) {
        for (key, value) in extra {
            target.insert(key.clone(), value.clone());
        }
    }
    send(app, state, command)
}

fn secret_entry(store_id: &str) -> Result<keyring::Entry, String> {
    if store_id.len() < 8 || store_id.len() > 80
        || !store_id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_') {
        return Err("无效的店铺标识".into());
    }
    keyring::Entry::new("cn.local.pdd-positive.ozon", store_id).map_err(|e| e.to_string())
}

#[tauri::command]
fn save_ozon_key(store_id: String, api_key: String) -> Result<(), String> {
    if api_key.trim().is_empty() {
        return Err("Api-Key 不能为空".into());
    }
    secret_entry(&store_id)?.set_password(api_key.trim()).map_err(|e| e.to_string())
}

#[tauri::command]
fn load_ozon_key(store_id: String) -> Result<Option<String>, String> {
    match secret_entry(&store_id)?.get_password() {
        Ok(value) => Ok(Some(value)),
        Err(keyring::Error::NoEntry) => Ok(None),
        Err(error) => Err(error.to_string()),
    }
}

#[tauri::command]
fn delete_ozon_key(store_id: String) -> Result<(), String> {
    match secret_entry(&store_id)?.delete_password() {
        Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
        Err(error) => Err(error.to_string()),
    }
}

fn cloud_token_entry() -> Result<keyring::Entry, String> {
    keyring::Entry::new("cn.local.pdd-positive.cloud", "api-token").map_err(|e| e.to_string())
}

#[tauri::command]
fn save_cloud_token(token: String) -> Result<(), String> {
    let token = token.trim();
    if !(32..=128).contains(&token.len())
        || !token.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '~' | '-'))
    {
        return Err("API 令牌须为 32 至 128 位字母、数字、_、~ 或 -".into());
    }
    cloud_token_entry()?.set_password(token).map_err(|e| e.to_string())
}

#[tauri::command]
fn load_cloud_token() -> Result<Option<String>, String> {
    match cloud_token_entry()?.get_password() {
        Ok(value) => Ok(Some(value)),
        Err(keyring::Error::NoEntry) => Ok(None),
        Err(error) => Err(error.to_string()),
    }
}

#[tauri::command]
fn delete_cloud_token() -> Result<(), String> {
    match cloud_token_entry()?.delete_password() {
        Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
        Err(error) => Err(error.to_string()),
    }
}

#[tauri::command]
fn stop_collector(state: State<Collector>) -> Result<(), String> {
    let mut slot = state.0.lock().map_err(|e| e.to_string())?;
    if let Some((_, stdin)) = slot.as_mut() {
        stdin.write_all(b"{\"action\":\"stop\"}\n").map_err(|e| e.to_string())?;
    }
    Ok(())
}

fn main() {
    tauri::Builder::default()
        .manage(Collector::default())
        .invoke_handler(tauri::generate_handler![start_login, start_collector, resume_collector,
            collector_checkpoint, stop_collector, sync_cloud,
            import_ozon, ozon_import_status, ozon_command, save_ozon_key, load_ozon_key, delete_ozon_key,
            save_cloud_token, load_cloud_token, delete_cloud_token])
        .run(tauri::generate_context!())
        .expect("tauri runtime error");
}
