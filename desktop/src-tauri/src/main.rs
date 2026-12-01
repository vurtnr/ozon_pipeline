#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs::{create_dir_all, OpenOptions};
use std::io::{Read, Write};
use std::net::{Ipv4Addr, Shutdown, TcpListener, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread::sleep;
use std::time::Duration;
use tauri::{AppHandle, Manager, RunEvent, State};

struct BackendProcess {
    child: Child,
    url: String,
}

#[derive(Default)]
struct BackendState(Mutex<Option<BackendProcess>>);

#[cfg(debug_assertions)]
fn backend_command(_app: &AppHandle) -> Result<(PathBuf, Command), String> {
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../..")
        .canonicalize()
        .map_err(|error| format!("无法定位项目目录：{error}"))?;
    let python = if cfg!(windows) { "python" } else { "python3" };
    let mut command = Command::new(python);
    command
        .arg(root.join("desktop_backend.py"))
        .current_dir(&root);
    Ok((root, command))
}

#[cfg(not(debug_assertions))]
fn backend_command(app: &AppHandle) -> Result<(PathBuf, Command), String> {
    let runtime_dir = app
        .path()
        .app_data_dir()
        .map_err(|error| format!("无法定位用户数据目录：{error}"))?;
    let executable = if cfg!(windows) {
        "ozon-backend.exe"
    } else {
        "ozon-backend"
    };
    let backend = app
        .path()
        .resource_dir()
        .map_err(|error| format!("无法定位应用资源：{error}"))?
        .join("backend")
        .join("ozon-backend")
        .join(executable);
    if !backend.is_file() {
        return Err(format!("内置后端不存在：{}", backend.display()));
    }
    Ok((runtime_dir, Command::new(backend)))
}

fn local_port() -> Result<u16, String> {
    TcpListener::bind((Ipv4Addr::LOCALHOST, 0))
        .map_err(|error| format!("无法分配本地端口：{error}"))?
        .local_addr()
        .map(|address| address.port())
        .map_err(|error| format!("无法读取本地端口：{error}"))
}

fn is_ready(port: u16) -> bool {
    let address = (Ipv4Addr::LOCALHOST, port);
    let Ok(mut stream) = TcpStream::connect_timeout(&address.into(), Duration::from_millis(250))
    else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
    if stream
        .write_all(b"GET /select HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
        .is_err()
    {
        return false;
    }
    let mut response = [0; 32];
    let ready = stream
        .read(&mut response)
        .map(|size| response[..size].starts_with(b"HTTP/"))
        .unwrap_or(false);
    let _ = stream.shutdown(Shutdown::Both);
    ready
}

#[tauri::command]
fn start_backend(app: AppHandle, state: State<'_, BackendState>) -> Result<String, String> {
    let mut guard = state.0.lock().map_err(|_| "后端状态锁已损坏".to_string())?;
    if let Some(process) = guard.as_mut() {
        match process.child.try_wait() {
            Ok(None) => return Ok(process.url.clone()),
            Ok(Some(_)) => {
                *guard = None;
            }
            Err(error) => return Err(format!("无法读取后端进程状态：{error}")),
        }
    }

    let (runtime_dir, mut command) = backend_command(&app)?;
    create_dir_all(&runtime_dir).map_err(|error| format!("无法创建用户数据目录：{error}"))?;
    let log_path = runtime_dir.join("desktop-backend.log");
    let log = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&log_path)
        .map_err(|error| format!("无法创建后端日志：{error}"))?;
    let log_error = log.try_clone().map_err(|error| error.to_string())?;
    let port = local_port()?;
    if let Some(url) = option_env!("OZON_SHARED_LEDGER_URL") {
        command.env("OZON_SHARED_LEDGER_URL", url);
    }
    command
        .arg(port.to_string())
        .env("OZON_RUNTIME_ROOT", &runtime_dir)
        .env("OZON_DESKTOP", "1")
        .env("OZON_DESKTOP_PID", std::process::id().to_string())
        .env("PYTHONUNBUFFERED", "1")
        .current_dir(&runtime_dir)
        .stdout(Stdio::from(log))
        .stderr(Stdio::from(log_error));
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000);
    }

    let mut child = command.spawn().map_err(|error| {
        format!(
            "无法启动本地后端：{error}{}",
            if cfg!(debug_assertions) {
                "；开发模式需要 Python 3 及项目依赖"
            } else {
                ""
            }
        )
    })?;
    let url = format!("http://127.0.0.1:{port}/setup");
    for _ in 0..300 {
        if is_ready(port) {
            *guard = Some(BackendProcess {
                child,
                url: url.clone(),
            });
            return Ok(url);
        }
        if child
            .try_wait()
            .map_err(|error| error.to_string())?
            .is_some()
        {
            return Err(format!(
                "本地后端已退出，请查看日志：{}",
                log_path.display()
            ));
        }
        sleep(Duration::from_millis(100));
    }
    let _ = child.kill();
    let _ = child.wait();
    Err(format!(
        "本地后端启动超时，请查看日志：{}",
        log_path.display()
    ))
}

fn main() {
    tauri::Builder::default()
        .manage(BackendState::default())
        .invoke_handler(tauri::generate_handler![start_backend])
        .build(tauri::generate_context!())
        .expect("无法构建 Ozon 桌面应用")
        .run(|app, event| {
            if matches!(event, RunEvent::ExitRequested { .. } | RunEvent::Exit) {
                if let Ok(mut guard) = app.state::<BackendState>().0.lock() {
                    if let Some(mut process) = guard.take() {
                        let _ = process.child.kill();
                        let _ = process.child.wait();
                    }
                }
            }
        });
}
