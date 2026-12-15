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
fn sync_cloud(app: AppHandle, state: State<Collector>, operation: String,
    base: String, token: String, items: Vec<Value>,
) -> Result<(), String> {
    send(app, state, json!({"action": "cloud", "operation": operation,
        "base": base, "token": token, "items": items}))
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
        .invoke_handler(tauri::generate_handler![start_login, start_collector, stop_collector, sync_cloud])
        .run(tauri::generate_context!())
        .expect("tauri runtime error");
}
